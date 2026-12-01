#!/usr/bin/env bash
# Provision Bed Flow on Google Cloud. Review before running; costs apply (the free trial covers a demo).
# Usage: PROJECT=my-project REGION=us-central1 ./deploy/gcp.sh
set -euo pipefail
: "${PROJECT:?set PROJECT}"; REGION="${REGION:-us-central1}"
gcloud config set project "$PROJECT"
gcloud services enable pubsub.googleapis.com run.googleapis.com firestore.googleapis.com \
  bigquery.googleapis.com aiplatform.googleapis.com artifactregistry.googleapis.com monitoring.googleapis.com

# Event bus (ADR 0001, 0003, 0004): ordering by hospital, 7-day retention, dead-letter after 5 attempts.
gcloud pubsub topics create bed-events --message-retention-duration=7d
gcloud pubsub topics create bed-events-dlq
gcloud pubsub subscriptions create bed-board-processor --topic=bed-events \
  --enable-message-ordering --ack-deadline=30 \
  --dead-letter-topic=bed-events-dlq --max-delivery-attempts=5

# Analytics: every event streams to BigQuery on its own subscription, so it can lag without touching the board.
bq --location=US mk -d bedflow || true
bq mk --table bedflow.events_raw data:STRING,attributes:JSON,publish_time:TIMESTAMP,message_id:STRING,subscription_name:STRING || true
gcloud pubsub subscriptions create bed-events-to-bq --topic=bed-events \
  --bigquery-table="$PROJECT:bedflow.events_raw" --write-metadata

# Bed state store.
gcloud firestore databases create --location="$REGION" --type=firestore-native || true

# Services (one image).
gcloud artifacts repositories create bedflow --repository-format=docker --location="$REGION" || true
IMAGE="$REGION-docker.pkg.dev/$PROJECT/bedflow/bedflow:latest"
gcloud builds submit --tag "$IMAGE" --file deploy/Dockerfile .
gcloud run deploy bed-board-processor --image "$IMAGE" --region "$REGION" --no-allow-unauthenticated \
  --min-instances=2 --no-cpu-throttling --command python --args=-m,bedflow.worker
gcloud run deploy bed-board-api --image "$IMAGE" --region "$REGION" --no-allow-unauthenticated   # front with IAP
gcloud run deploy placement-mcp --image "$IMAGE" --region "$REGION" --ingress=internal \
  --command python --args=-m,agent.mcp_server

# Length-of-stay model: run ml/bqml/01-05 (02 registers the model in Vertex AI Model Registry);
# schedule 04_predict.sql every 15 minutes as a BigQuery scheduled query.
echo "Now run ml/bqml/*.sql in order and create the scheduled query for 04_predict.sql."
