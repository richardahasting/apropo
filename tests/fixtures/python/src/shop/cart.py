"""Shopping cart model. (A module docstring is not an entry.)"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from typing import Protocol, overload


@dataclass(frozen=True)
class LineItem:
    """One product in a cart, with its quantity and unit price.

    The total is computed, never stored.
    """

    sku: str
    quantity: int

    @property
    def total(self) -> int:
        """The line's price: quantity times unit price, in cents."""
        return self.quantity

    @property
    def undocumented_getter(self) -> int:
        return 0

    @total.setter
    def total(self, value: int) -> None:
        """Setters are never listed."""

    def _private(self) -> None:
        """Not public."""

    def __repr__(self) -> str:
        return "LineItem"


class Cart:
    """A customer's cart; see :class:`~shop.cart.LineItem` and :meth:`add`."""

    class Discount:
        """A percentage off the whole cart, e.g. 10 for ten percent."""

    def add(self, item: LineItem, *, merge: bool = True) -> None:
        """Add ``item``, merging it into an existing line for the same SKU."""

    @overload
    def get(self, sku: str) -> LineItem: ...
    @overload
    def get(self, index: int) -> LineItem: ...
    def get(self, key):
        """Look up a line by SKU or position."""

    async def checkout(self, payment) -> str:
        r"""Charge the payment method and return the order id \ (raw docstring)."""

    @classmethod
    def empty(cls) -> Cart:
        '''An empty cart.'''

    def undocumented(self):
        pass


class Status(enum.Enum):
    """Where a cart is in checkout."""

    OPEN = 1


class PriceSource(Protocol):
    """Anything that can price a SKU."""

    def price(self, sku: str) -> int: ...


def total_of(items: list[LineItem], /, *extra: int, **options) -> int:
    """Sum the line totals.

    Args:
        items: the lines.
    """


def _helper() -> None:
    """Private: not listed."""


if True:
    def conditional() -> None:
        """Defined under an if: not API."""
