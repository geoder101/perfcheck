"""Application-level Prometheus metrics for the perfcheck demo.

Metrics expose request counts by bounded label, request latency as a histogram,
and gauges for in-flight work and queue depth. Labels are intentionally bounded
(method, endpoint, status) so they never carry arbitrary search strings or
request identifiers.
"""

from __future__ import annotations

from prometheus_client import (
    Counter,
    Gauge,
    Histogram,
)

REQUESTS_TOTAL = Counter(
    "catalog_search_requests_total",
    "Total catalog search requests by method, endpoint, and status.",
    ("method", "endpoint", "status"),
)
LATENCY = Histogram(
    "catalog_search_request_duration_seconds",
    "Catalog search request latency in seconds.",
    ("endpoint",),
)
IN_FLIGHT = Gauge(
    "catalog_search_in_flight_requests",
    "Catalog search requests currently being handled.",
)
QUEUE_DEPTH = Gauge(
    "catalog_search_queue_depth",
    "Catalog search requests waiting for a worker.",
)
