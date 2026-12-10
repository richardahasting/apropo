"""Only what __all__ lists is public here."""

__all__ = ["exported", "Visible"]


def exported(x):
    """Listed in __all__."""


def not_exported(x):
    """Public by name, but __all__ leaves it out."""


class Visible:
    """Listed in __all__."""
