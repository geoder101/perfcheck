"""Search and work profiles for the perfcheck demo.

Both implementations apply the same ranking rules, so they return identical
results. The work profile controls how much CPU work a single request performs;
only the regressed profile rebuilds the searchable representation on every
call and performs the redundant recomputation that the regression adds.

The per-request work is configured with environment variables so the two
implementations stay far apart in latency:

- ``APP_BASELINE_UNITS`` drives baseline work (~15 ms). At four workers the
  baseline sustains a request rate well above the load profiles, so load alone
  never forces a queue for baseline and baseline-vs-baseline stays low variance.
- ``APP_REGRESSED_UNITS`` drives regressed work (~150 ms). At four workers the
  regressed profile sustains far less load, so a substantial arrival rate fills
  the pool, queues requests, and raises latency.

The ratio is deliberately large so a genuine regression produces a clear,
reproducible signal while identical implementations stay within the practical
threshold.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass

from .catalog import Product, catalog, normalize_text

DEFAULT_LIMIT = 10

BASELINE_UNITS = int(os.environ.get("APP_BASELINE_UNITS", "15000"))
REGRESSED_UNITS = int(os.environ.get("APP_REGRESSED_UNITS", "180000"))
SUPPORTED_SORT = ("relevance", "price_asc", "price_desc")


@dataclass(frozen=True)
class SearchRequest:
    """A normalized search request."""

    query: str = ""
    category: str = ""
    sort: str = "relevance"
    limit: int = DEFAULT_LIMIT


@dataclass(frozen=True)
class SearchResult:
    """A deterministic, stable search result."""

    query: str
    category: str
    sort: str
    limit: int
    ids: tuple[int, ...]


def rank_products(
    products: tuple[Product, ...],
    request: SearchRequest,
) -> list[int]:
    """Score every product by query-token overlap and return ranked ids.

    Scoring is order-independent and deterministic. The result is stable for
    equal scores because the catalog tuple is immutable and sorted.
    """
    query_tokens = set(normalize_text(request.query))
    scored: list[tuple[int, int, int]] = []
    for product in products:
        score = 0
        for token in normalize_text(product.name):
            if token in query_tokens:
                score += 1
        if request.category and product.category != request.category:
            continue
        if score > 0:
            scored.append((score, -product.product_id, product.product_id))
    scored.sort(key=lambda entry: (entry[0], entry[1]), reverse=True)
    ids = [entry[2] for entry in scored]
    if not ids:
        ids = _fallback_ids(products, request.category)
    return ids


def _fallback_ids(
    products: tuple[Product, ...],
    category: str,
) -> list[int]:
    """Return matching ids when no token overlap exists."""
    return [
        product.product_id
        for product in products
        if (not category or product.category == category)
    ]


def _normalized_names(products: tuple[Product, ...]) -> dict[int, tuple[str, ...]]:
    """Return a mapping of product id to its normalized name tokens."""
    return {product.product_id: normalize_text(product.name) for product in products}


def _work_units(units: int) -> None:
    """Perform a small, deterministic amount of CPU work per unit."""
    digest = hashlib.sha256(b"perfcheck-demo-work")
    for _ in range(units):
        digest = hashlib.sha256(digest.digest())
        _ = digest.hexdigest()


def apply_sort(ids: list[int], sort: str) -> list[int]:
    """Order ids by relevance, ascending, or descending price."""
    if sort == "price_asc":
        return sorted(ids, key=price_of)
    if sort == "price_desc":
        return sorted(ids, key=price_of, reverse=True)
    return ids


def price_of(product_id: int) -> float:
    """Return the price for one product id from the catalog."""
    for product in catalog():
        if product.product_id == product_id:
            return product.price
    return 0.0


def search(request: SearchRequest, implementation: str) -> SearchResult:
    """Execute a search under the given implementation profile.

    ``baseline`` performs a single pass of configured work, then ranks.
    ``regressed`` performs the same rank plus repeated re-normalization and
    redundant recomputation of the searchable representation, mirroring a
    regression that repeated work instead of a change in results.
    """
    if implementation == "baseline":
        _work_units(BASELINE_UNITS)
        ids = rank_products(catalog(), request)
    elif implementation == "regressed":
        _work_units(REGRESSED_UNITS)
        _ = _normalized_names(catalog())
        for _ in range(3):
            _ = _normalized_names(catalog())
            _work_units(BASELINE_UNITS)
        ids = rank_products(catalog(), request)
    else:
        msg = f"unknown implementation: {implementation!r}"
        raise ValueError(msg)
    ordered = apply_sort(ids, request.sort)[: request.limit]
    return SearchResult(
        query=request.query,
        category=request.category,
        sort=request.sort,
        limit=request.limit,
        ids=tuple(ordered),
    )
