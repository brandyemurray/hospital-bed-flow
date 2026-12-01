FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY bedflow bedflow
COPY agent agent
COPY schemas schemas
ENV PORT=8080
# One image, three services; Cloud Run sets the command per service (see deploy/gcp.sh).
CMD ["sh", "-c", "uvicorn bedflow.api:app --host 0.0.0.0 --port ${PORT}"]
