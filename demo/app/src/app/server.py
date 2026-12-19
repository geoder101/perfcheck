"""HTTP front end for the perfcheck catalog-search demo.

A shared :class:`SearchState` holds the active implementation and a bounded
worker pool. Each request is handled by its own thread and then submitted to the
pool, so offered load above pool capacity naturally increases both queue depth
and observed latency.
"""

from __future__ import annotations

import json
import logging
import os
import signal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from time import perf_counter
from typing import override
from urllib.parse import parse_qs, urlsplit

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    REGISTRY,
    generate_latest,
)

from .metrics import IN_FLIGHT, LATENCY, QUEUE_DEPTH, REQUESTS_TOTAL
from .search import DEFAULT_LIMIT, SUPPORTED_SORT, SearchRequest, search
from .worker import BoundedPool

LOGGER = logging.getLogger(__name__)
MAX_WORKERS = 4
SEARCH_TIMEOUT_SECONDS = 30
_STATE_REF: list[SearchState | None] = [None]


class SearchState:
    """Mutable per-process state shared across request handler threads."""

    def __init__(self, implementation: str) -> None:
        """Create state bound to a named implementation profile."""
        if implementation not in ("baseline", "regressed"):
            msg = f"unknown implementation: {implementation!r}"
            raise ValueError(msg)
        self.implementation: str = implementation
        self.pool: BoundedPool = BoundedPool(MAX_WORKERS, QUEUE_DEPTH)


class SearchHandler(BaseHTTPRequestHandler):
    """Handle health, metrics, and catalog search requests."""

    protocol_version: str = "HTTP/1.1"

    def do_GET(self) -> None:
        """Route GET requests to their handlers."""
        path = urlsplit(self.path).path
        try:
            if path == "/health":
                self._send_json(
                    200, {"status": "ok", "implementation": state().implementation}
                )
            elif path == "/metrics":
                self._serve_metrics()
            elif path == "/api/search":
                self._handle_search()
            else:
                self._send_json(404, {"error": "not found"})
        except BrokenPipeError, ConnectionResetError:
            LOGGER.info("client disconnected during response")

    @override
    def log_message(self, format: str, *args: str | int) -> None:
        """Record access logs without stack noise."""
        LOGGER.info("%s - %s", self.address_string(), format % args)

    def _serve_metrics(self) -> None:
        """Return the default Prometheus registry exposition."""
        body = generate_latest(REGISTRY)
        self.send_response(200)
        self.send_header("Content-Type", CONTENT_TYPE_LATEST)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        _ = self.wfile.write(body)

    def _handle_search(self) -> None:
        """Parse a search request, execute it, and expose metrics."""
        params = parse_qs(urlsplit(self.path).query)
        raw_limit = params.get("limit", [str(DEFAULT_LIMIT)])[0]
        try:
            limit = int(raw_limit)
        except ValueError:
            self._send_json(400, {"error": "limit must be a positive integer"})
            return
        if limit < 1:
            self._send_json(400, {"error": "limit must be a positive integer"})
            return
        sort = params.get("sort", ["relevance"])[0]
        if sort not in SUPPORTED_SORT:
            self._send_json(400, {"error": f"sort must be one of {SUPPORTED_SORT}"})
            return
        request = SearchRequest(
            query=(params.get("q") or params.get("query") or [""])[0],
            category=(params.get("category") or [""])[0],
            sort=sort,
            limit=limit,
        )
        active = state()
        start = perf_counter()
        IN_FLIGHT.inc()
        future = None
        try:
            future = active.pool.submit(lambda: search(request, active.implementation))
            remaining = max(0, SEARCH_TIMEOUT_SECONDS - (perf_counter() - start))
            result = future.result(timeout=remaining)
        except Exception:
            if future is not None:
                _ = future.cancel()
            LOGGER.exception("Search worker failed")
            REQUESTS_TOTAL.labels("GET", "/api/search", "500").inc()
            self._send_json(500, {"error": "search failed"})
            return
        finally:
            IN_FLIGHT.dec()
        LATENCY.labels(endpoint="/api/search").observe(perf_counter() - start)
        REQUESTS_TOTAL.labels("GET", "/api/search", "200").inc()
        self._send_json(
            200,
            {
                "query": request.query,
                "category": request.category,
                "sort": request.sort,
                "count": len(result.ids),
                "ids": list(result.ids),
            },
        )

    def _send_json(self, status: int, payload: dict[str, object]) -> None:
        """Serialize a JSON response with an explicit content length."""
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        _ = self.wfile.write(body)


def serve(
    host: str | None = None,
    port: int = 8000,
    implementation: str = "baseline",
) -> None:
    """Start the search server and block until interrupted."""
    resolved_host = host if host is not None else os.environ.get("APP_HOST", "0.0.0.0")  # noqa: S104 - bind to all interfaces within the container network.
    state = SearchState(implementation)
    _STATE_REF[0] = state
    server = ThreadingHTTPServer((resolved_host, port), SearchHandler)
    LOGGER.info(
        "search server ready on %s:%s implementation=%s",
        resolved_host,
        port,
        state.implementation,
    )

    def _shutdown(_signum: object, _frame: object) -> None:
        # Raise out of ``serve_forever``'s select loop. ``server.shutdown()``
        # cannot be called from here: the signal runs on the same thread that
        # runs the loop, so it would wait for a loop iteration that can never
        # arrive and deadlock until the container is SIGKILLed.
        LOGGER.info("shutting down search server")
        raise KeyboardInterrupt

    _ = signal.signal(signal.SIGTERM, _shutdown)
    _ = signal.signal(signal.SIGINT, _shutdown)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        LOGGER.info("search server stopped")
    finally:
        server.server_close()
        state.pool.shutdown()


def state() -> SearchState:
    """Return the process search state created at start, if any."""
    value = _STATE_REF[0]
    if value is None:
        msg = "server not started"
        raise RuntimeError(msg)
    return value


def main() -> None:
    """Run the server using environment configuration."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    serve(
        port=int(os.environ.get("APP_PORT", "8000")),
        implementation=os.environ.get("APP_IMPLEMENTATION", "baseline"),
    )


if __name__ == "__main__":
    main()
