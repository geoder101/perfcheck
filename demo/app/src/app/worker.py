"""A bounded worker pool that surfaces queueing as observable metrics.

Requests submit work to a fixed-size pool. When every worker is busy a request
waits, and that wait is included in the observed request latency. The number of
waiting requests is surfaced through a gauge so saturation becomes visible in
Grafana without perfcheck needing to reason about the queue directly.
"""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

    from prometheus_client import Gauge


class BoundedPool:
    """Submit work to a fixed pool while tracking waiting requests."""

    def __init__(self, max_workers: int, queue_depth: Gauge) -> None:
        """Bind the pool to a gauge that reports the current wait count."""
        self._executor: ThreadPoolExecutor = ThreadPoolExecutor(max_workers=max_workers)
        self._queue_depth: Gauge = queue_depth

    def submit[T](self, function: Callable[[], T]) -> Future[T]:
        """Queue work in arrival order and return its future immediately.

        Let the executor own the queue so new requests cannot steal slots from
        older waiters. The gauge counts tasks until they start or are cancelled.
        """
        self._queue_depth.inc()

        def execute() -> T:
            self._queue_depth.dec()
            return function()

        def completed(future: Future[T]) -> None:
            if future.cancelled():
                self._queue_depth.dec()

        try:
            future = self._executor.submit(execute)
        except RuntimeError:
            self._queue_depth.dec()
            raise
        future.add_done_callback(completed)
        return future

    def shutdown(self) -> None:
        """Cancel waiting work and release workers as active tasks finish."""
        self._executor.shutdown(wait=False, cancel_futures=True)
