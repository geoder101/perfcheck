"""Deterministic product catalog for the perfcheck demo.

The catalog is fixed at import time so that every request, regardless of the
selected implementation, ranks the same products in the same order. The
search implementations differ only in how much work they perform, never in
what they return.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

SEASON = ("spring", "summer", "autumn", "winter")
MATERIAL = ("cotton", "linen", "wool", "nylon", "polyester")
COLOR = ("charcoal", "ivory", "olive", "crimson", "slate")
STOPWORDS = frozenset({"the", "a", "an", "of", "and", "for", "with"})


@dataclass(frozen=True, slots=True)
class Product:
    """One catalog entry with a fixed, human-friendly profile."""

    product_id: int
    name: str
    season: str
    material: str
    color: str
    variant: int

    @property
    def category(self) -> str:
        """Return the season as the filterable category."""
        return self.season

    @property
    def price(self) -> float:
        """Return a deterministic pseudo-price in whole dollars."""
        return 19.0 + (self.product_id % 17) * 5.0


@lru_cache(maxsize=1)
def catalog() -> tuple[Product, ...]:
    """Return the full immutable catalog, generated once and reused."""
    products: list[Product] = []
    index = 0
    for season in SEASON:
        for material in MATERIAL:
            for color in COLOR:
                for variant in (1, 2, 3):
                    index += 1
                    products.append(
                        Product(
                            product_id=index,
                            name=f"{color} {material} {season} {variant}",
                            season=season,
                            material=material,
                            color=color,
                            variant=variant,
                        )
                    )
    return tuple(products)


def normalize_text(value: str) -> tuple[str, ...]:
    """Lowercase, split, and drop stopwords from a search string."""
    return tuple(token for token in value.casefold().split() if token not in STOPWORDS)
