workspace "Bed Flow" "Event-driven bed management for Riverbend Health (fictional, 180 hospitals)." {

    model {
        supervisor = person "Bed manager / house supervisor" "Finds beds for admitted patients."
        chargeNurse = person "Charge nurse" "Approves or rejects placements for their unit."
        evs = person "EVS lead" "Tracks bed cleaning."
        director = person "Patient flow director" "Watches flow and boarding across the network."

        ehr = softwareSystem "EHR + interface engines" "One per hospital. Emit HL7 v2 ADT (A01/A02/A03/A11/A13)." "External"
        evsSystem = softwareSystem "EVS system" "Bed cleaning status." "External"
        llm = softwareSystem "Approved LLM endpoint" "Vertex AI, covered by a BAA." "External"

        bedflow = softwareSystem "Bed Flow" "Keeps a trustworthy bed board and recommends placements a human approves." {
            edge = container "Edge adapter" "Maps HL7/EVS to canonical events, pseudonymizes, assigns event_id and source_seq." "Python, Cloud Run (one per hospital)"
            topic = container "bed-events topic" "Durable event bus. Ordering key = hospital_id." "Pub/Sub" "Queue"
            dlq = container "dead-letter topic" "Events that fail validation." "Pub/Sub" "Queue"
            processor = container "Board processor" "Idempotent, order-safe apply with per-bed versions. Bounded queues, flow control." "Python, Cloud Run"
            store = container "Bed state store" "Current state and version per bed; applied event IDs; bed history." "Firestore" "Database"
            api = container "Bed board API + UI" "Board, freshness, placement queue, approve/reject." "FastAPI, Cloud Run"
            mcp = container "Placement tools (MCP server)" "get_bed_board, get_patient_needs, check_eligibility, predict_length_of_stay, propose_placement." "Python MCP, Cloud Run"
            agent = container "Placement agent" "Ranks eligible beds and explains with citations; deterministic fallback." "Python, Cloud Run"
            warehouse = container "Analytics warehouse" "Event history, flow metrics, LOS training data and predictions." "BigQuery" "Database"
            losModel = container "Length-of-stay model" "Boosted trees; batch predictions every 15 min; drift and segment calibration." "BigQuery ML + Vertex AI Model Registry"
            otel = container "Telemetry" "Traces and metrics; SLO and error budget." "OpenTelemetry Collector, Cloud Monitoring/Trace"
        }

        ehr -> edge "Sends ADT" "HL7 v2 over MLLP"
        evsSystem -> edge "Sends bed status" "HTTPS"
        edge -> topic "Publishes canonical events" "Pub/Sub"
        edge -> dlq "Rejects invalid messages" "Pub/Sub"
        topic -> processor "Delivers (at least once)" "Pull, flow-controlled"
        topic -> warehouse "Streams all events" "BigQuery subscription"
        processor -> store "Conditional writes (version check)" "Firestore transactions"
        api -> store "Reads board, writes decisions"
        supervisor -> api "Views board, requests placement" "HTTPS"
        chargeNurse -> api "Approves or rejects" "HTTPS"
        evs -> api "Views cleaning queue" "HTTPS"
        director -> warehouse "Network flow dashboards" "Looker"
        api -> agent "Requests a recommendation"
        agent -> mcp "Calls tools" "MCP"
        agent -> llm "Ranks and explains (eligible beds only)" "HTTPS"
        mcp -> store "Reads board, stores PENDING proposals"
        mcp -> losModel "Reads predictions"
        losModel -> warehouse "Trains on and writes predictions to"
        api -> topic "Publishes approved placements" "Pub/Sub"
        processor -> otel "Spans + metrics" "OTLP"
        api -> otel "Spans + metrics" "OTLP"
        agent -> otel "Spans + metrics" "OTLP"
    }

    views {
        systemContext bedflow "Context" {
            include *
            autoLayout lr
        }
        container bedflow "Containers" {
            include *
            autoLayout lr
        }
        styles {
                        element "Person" {
                shape Person
                background #2B6270
                color #ffffff
            }
                        element "Software System" {
                background #173F49
                color #ffffff
            }
                        element "Container" {
                background #2B6270
                color #ffffff
            }
                        element "External" {
                background #9AA9AC
                color #ffffff
            }
                        element "Database" {
                shape Cylinder
            }
                        element "Queue" {
                shape Pipe
            }
        }
    }
}
