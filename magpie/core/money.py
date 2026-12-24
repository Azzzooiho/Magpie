"""Exact money: whole minor units (cents) plus a currency. Never floats."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

DECIMALS = {"JPY": 0, "KRW": 0, "VND": 0, "CLP": 0}
SYMBOLS = {"USD": "$", "GBP": "£", "EUR": "€"}


class CurrencyMismatch(ValueError):
    pass


@dataclass(frozen=True)
class Money:
    minor: int
    currency: str

    def __post_init__(self) -> None:
        if isinstance(self.minor, bool) or not isinstance(self.minor, int):
            raise TypeError("amounts are whole minor units")

    @classmethod
    def parse(cls, text: str, currency: str) -> "Money":
        """Read a decimal string such as '23.99'. Refuses anything it can't hold exactly."""
        try:
            scaled = Decimal(str(text)).scaleb(DECIMALS.get(currency, 2))
        except InvalidOperation as exc:
            raise ValueError(f"not an amount: {text!r}") from exc
        if not scaled.is_finite() or scaled != scaled.to_integral_value():
            raise ValueError(f"not an exact {currency} amount: {text!r}")
        return cls(int(scaled), currency)

    def _same(self, other: "Money") -> None:
        if not isinstance(other, Money):
            raise TypeError("can only combine money with money")
        if other.currency != self.currency:
            raise CurrencyMismatch(f"{self.currency} and {other.currency} can't be mixed")

    def __add__(self, other: "Money") -> "Money":
        self._same(other)
        return Money(self.minor + other.minor, self.currency)

    def __sub__(self, other: "Money") -> "Money":
        self._same(other)
        return Money(self.minor - other.minor, self.currency)

    def __lt__(self, other: "Money") -> bool:
        self._same(other)
        return self.minor < other.minor

    def __le__(self, other: "Money") -> bool:
        self._same(other)
        return self.minor <= other.minor

    def __gt__(self, other: "Money") -> bool:
        self._same(other)
        return self.minor > other.minor

    def __ge__(self, other: "Money") -> bool:
        self._same(other)
        return self.minor >= other.minor

    def __str__(self) -> str:
        places = DECIMALS.get(self.currency, 2)
        number = f"{Decimal(self.minor).scaleb(-places):,.{places}f}"
        symbol = SYMBOLS.get(self.currency)
        return f"{symbol}{number}" if symbol else f"{number} {self.currency}"
