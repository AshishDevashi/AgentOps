"""Bounded telemetry with a fixed vocabulary and no application payload capture."""

import json
import logging
import math
import os
import re
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from importlib import import_module
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from agentops_domain.tools import CATALOG
from agentops_domain.wire import is_endpoint
from opentelemetry import metrics, trace
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.metrics import CallbackOptions, Observation
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Link, Span
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

TRACER = trace.get_tracer("agentops", "1.0.0")
METER = metrics.get_meter("agentops", "1.0.0")
LOG = logging.getLogger("agentops.structured")
PROPAGATOR = TraceContextTextMapPropagator()

STATES = frozenset(
    {
        "QUEUED",
        "RUNNING",
        "WAITING_APPROVAL",
        "CANCELLING",
        "CANCELLED",
        "SUCCEEDED",
        "FAILED",
        "TIMED_OUT",
        "NEEDS_RECONCILIATION",
    }
)
PROVIDERS = frozenset({"fake", "openai_compatible", "bedrock"})
LABELS = {
    "state": STATES,
    "status": frozenset({"1xx", "2xx", "3xx", "4xx", "5xx"}),
    "tool": frozenset(CATALOG),
    "outcome": frozenset({"succeeded", "failed", "denied", "unknown"}),
    "decision": frozenset({"allow", "require_approval", "deny"}),
    "provider": PROVIDERS,
    "direction": frozenset({"input", "output"}),
}
COUNTER_LABELS = {
    "http_requests": ("status",),
    "executions": ("state",),
    "tool_calls": ("tool", "outcome"),
    "policy_decisions": ("decision",),
    "policy_unavailable": (),
    "model_tokens": ("provider", "direction"),
    "model_cost_usd": ("provider",),
    "workflow_failures": (),
    "reconciliations": (),
    "budget_exhaustions": (),
}
HISTOGRAM_LABELS = {
    "execution_duration_seconds": (),
    "tool_call_duration_seconds": ("tool",),
    "approval_wait_seconds": (),
    "model_request_duration_seconds": ("provider",),
}
GAUGES = (
    "active_executions",
    "approvals_pending",
    "approvals_expiring",
    "outbox_lag_seconds",
    "unknown_invocations",
)
COUNTERS = {name: METER.create_counter("agentops_" + name) for name in COUNTER_LABELS}
HISTOGRAMS = {
    name: METER.create_histogram("agentops_" + name) for name in HISTOGRAM_LABELS
}
_service: str | None = None
_logger: LoggerProvider | None = None


def accepted(expected: tuple[str, ...], attributes: dict[str, str]) -> bool:
    return set(attributes) == set(expected) and all(
        value in LABELS[key] for key, value in attributes.items()
    )


def count(name: str, value: float = 1, **attributes: str) -> None:
    if (
        math.isfinite(value)
        and value >= 0
        and accepted(COUNTER_LABELS[name], attributes)
    ):
        COUNTERS[name].add(value, attributes)


def duration(name: str, seconds: float, **attributes: str) -> None:
    if (
        math.isfinite(seconds)
        and seconds >= 0
        and accepted(HISTOGRAM_LABELS[name], attributes)
    ):
        HISTOGRAMS[name].record(seconds, attributes)


def snapshot(fetch: Callable[[], Mapping[str, float]]) -> None:
    for name in GAUGES:

        def read(_: CallbackOptions, name: str = name) -> list[Observation]:
            value = fetch().get(name)
            return [Observation(value)] if value is not None else []

        METER.create_observable_gauge("agentops_" + name, callbacks=[read])


def trace_headers() -> dict[str, str]:
    headers: dict[str, str] = {}
    PROPAGATOR.inject(headers)
    return {key: value for key, value in headers.items() if key == "traceparent"}


def parent(value: str | None) -> Context:
    return PROPAGATOR.extract(
        {"traceparent": value} if value else {}, context=Context()
    )


@contextmanager
def operation(
    name: str,
    *,
    execution: UUID | None = None,
    request_id: str | None = None,
    link_to: str | None = None,
    remote_parent: str | None = None,
) -> Iterator[Span]:
    attributes = {}
    if execution is not None:
        attributes["agentops.execution_id"] = str(execution)
    if request_id is not None and re.fullmatch(r"[0-9a-f]{32}", request_id):
        attributes["agentops.request_id"] = request_id
    linked = trace.get_current_span(parent(link_to)).get_span_context()
    context = (
        parent(remote_parent) if remote_parent else (Context() if link_to else None)
    )
    with TRACER.start_as_current_span(
        name,
        context=context,
        links=[Link(linked)] if linked.is_valid else [],
        attributes=attributes,
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        yield span


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        value = {
            "service": _service or "agentops",
            "environment": os.environ.get("AGENTOPS_ENVIRONMENT", "local"),
            "severity": record.levelname,
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "event": record.msg,
        }
        for key in ("request_id", "trace_id", "execution_id", "error_code"):
            if extra := getattr(record, key, None):
                value[key] = extra
        return json.dumps(value, separators=(",", ":"))


def event(
    name: str,
    *,
    execution: UUID | None = None,
    request_id: str | None = None,
    error_code: str | None = None,
) -> None:
    if not re.fullmatch(r"[a-z][a-z0-9_.]{1,63}", name):
        return
    attributes: dict[str, str] = {}
    if execution is not None:
        attributes["execution_id"] = str(execution)
    if request_id and re.fullmatch(r"[0-9a-f]{32}", request_id):
        attributes["request_id"] = request_id
    if error_code and re.fullmatch(r"[a-z][a-z0-9_.]{1,63}", error_code):
        attributes["error_code"] = error_code
    context = trace.get_current_span().get_span_context()
    if context.is_valid:
        attributes["trace_id"] = f"{context.trace_id:032x}"
    LOG.info(name, extra=attributes)


# Workload trust material is public, but must reference the deployment-approved CA.
_telemetry_ca: int | None = None


def configure(service: str) -> bool:
    """Start bounded exporters only for a configured private collector origin."""
    global _service, _logger, _telemetry_ca
    endpoint = os.environ.get("AGENTOPS_OTLP_ORIGIN")
    if _service:
        return _service == service and endpoint is not None
    _service = service
    LOG.setLevel(logging.INFO)
    LOG.propagate = False
    stream = logging.StreamHandler()
    stream.setFormatter(JsonFormatter())
    LOG.addHandler(stream)
    if not endpoint:
        return False
    if not is_endpoint(endpoint) or urlsplit(endpoint).path:
        raise ValueError("Telemetry requires a configured collector origin.")
    resource = Resource(
        {
            "service.name": service,
            "deployment.environment.name": os.environ.get(
                "AGENTOPS_ENVIRONMENT", "local"
            ),
        }
    )
    ca_path = None
    if endpoint.startswith("https://") and (
        ca := os.environ.get("AGENTOPS_WORKLOAD_CA_PEM")
    ):
        memfd = getattr(os, "memfd_create", None)
        if memfd is None:
            raise ValueError(
                "TLS telemetry material requires the Linux release container."
            )
        _telemetry_ca = int(memfd("agentops-otel-ca", getattr(os, "MFD_CLOEXEC")))
        os.write(_telemetry_ca, ca.encode("ascii"))
        ca_path = f"/proc/self/fd/{_telemetry_ca}"
    requests = import_module("requests")
    headers = {"Content-Type": "application/x-protobuf"}

    def http_session() -> Any:
        session = requests.Session()
        session.trust_env = False
        return session

    tracer = TracerProvider(resource=resource)
    tracer.add_span_processor(
        BatchSpanProcessor(
            OTLPSpanExporter(
                endpoint + "/v1/traces",
                timeout=2,
                certificate_file=ca_path,
                session=http_session(),
                headers=headers,
            ),
            max_queue_size=256,
            max_export_batch_size=64,
            schedule_delay_millis=1000,
        )
    )
    trace.set_tracer_provider(tracer)
    reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(
            endpoint + "/v1/metrics",
            timeout=2,
            certificate_file=ca_path,
            session=http_session(),
            headers=headers,
        ),
        export_interval_millis=5000,
        export_timeout_millis=3000,
    )
    metrics.set_meter_provider(
        MeterProvider(resource=resource, metric_readers=[reader])
    )
    logger = LoggerProvider(resource=resource)
    logger.add_log_record_processor(
        BatchLogRecordProcessor(
            OTLPLogExporter(
                endpoint + "/v1/logs",
                timeout=2,
                certificate_file=ca_path,
                session=http_session(),
                headers=headers,
            ),
            max_queue_size=256,
            max_export_batch_size=64,
            schedule_delay_millis=1000,
        )
    )
    LOG.addHandler(LoggingHandler(logger_provider=logger))
    _logger = logger
    return True


def shutdown() -> None:
    global _telemetry_ca
    tracer = trace.get_tracer_provider()
    meter = metrics.get_meter_provider()
    if _logger is not None:
        _logger.shutdown()
    if isinstance(tracer, TracerProvider):
        tracer.shutdown()
    if isinstance(meter, MeterProvider):
        meter.shutdown()
    if _telemetry_ca is not None:
        os.close(_telemetry_ca)
        _telemetry_ca = None
