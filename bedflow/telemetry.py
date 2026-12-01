"""OpenTelemetry setup: traces and metrics for the board pipeline.

Locally, metrics go to an in-memory reader (the load test reads them back) and traces are sampled.
In Google Cloud, set OTEL_EXPORTER_OTLP_ENDPOINT to the Collector sidecar, which exports to
Cloud Trace and Cloud Monitoring.
"""
from __future__ import annotations

import os

from opentelemetry import metrics, trace
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.sdk.trace.sampling import TraceIdRatioBased

# Latency buckets chosen around the 5 s SLO so the SLI can be read straight off the histogram.
LATENCY_BUCKETS = [0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 3, 5, 7.5, 10, 20, 30, 60, 120]

_state: dict = {}


def setup(service_name: str = "bed-board-processor", sample_ratio: float = 0.01):
    if _state:
        return _state
    resource = Resource.create({"service.name": service_name, "deployment.environment": os.getenv("ENV", "local")})
    reader = InMemoryMetricReader()
    views = [View(instrument_name="board_latency_seconds",
                  aggregation=ExplicitBucketHistogramAggregation(LATENCY_BUCKETS))]
    metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[reader], views=views))
    tp = TracerProvider(resource=resource, sampler=TraceIdRatioBased(sample_ratio))
    spans = InMemorySpanExporter()
    tp.add_span_processor(SimpleSpanProcessor(spans))
    if os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter  # pragma: no cover
        from opentelemetry.sdk.trace.export import BatchSpanProcessor  # pragma: no cover
        tp.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))  # pragma: no cover
    trace.set_tracer_provider(tp)
    meter = metrics.get_meter("bedflow")
    _state.update(
        reader=reader, spans=spans, tracer=trace.get_tracer("bedflow"),
        latency=meter.create_histogram("board_latency_seconds", unit="s",
                                       description="ADT event published -> bed board updated"),
        events=meter.create_counter("events_total", description="Events by outcome"),
        queue_depth=meter.create_histogram("partition_inflight", description="Messages held by a worker"),
    )
    return _state


def histogram_points(name: str = "board_latency_seconds"):
    data = _state["reader"].get_metrics_data()
    for rm in data.resource_metrics:
        for sm in rm.scope_metrics:
            for m in sm.metrics:
                if m.name == name:
                    return list(m.data.data_points)
    return []
