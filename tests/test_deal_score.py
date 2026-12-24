"""The worked examples from docs/deal-score.md, plus the awkward cases."""
import pytest

from magpie.core.deal_score import score
from magpie.core.money import CurrencyMismatch, Money


def usd(amount):
    return Money.parse(amount, "USD") if amount else None


@pytest.mark.parametrize("name, price, claimed, usual, low, fit, value, word", [
    ("new low", "13.99", "39.99", None, "15.99", 90, 95, "grab"),
    ("matched low", "14.99", "29.99", None, "14.99", 90, 88, "grab"),
    ("average sale", "19.99", "29.99", None, "8.99", 90, 46, "wait"),
    ("fake discount", "17.99", "59.99", "19.99", "9.99", 90, 18, "skip"),
    ("no history", "12.49", "24.99", None, None, 90, 67, "good"),
    ("permanent cut", "9.99", "19.99", "39.99", "7.99", 90, 77, "good"),
    ("poor taste match", "3.99", "39.99", None, "3.99", 20, 34, "skip"),
    ("once given away", "8.16", "24.99", None, "0.00", 90, 75, "good"),
])
def test_worked_examples(name, price, claimed, usual, low, fit, value, word):
    found = score(usd(price), usd(claimed), usd(usual), usd(low), fit=fit)
    assert (found.value, found.word) == (value, word)
    assert found.reason[0]


def test_the_fake_discount_is_explained_with_the_honest_numbers():
    found = score(usd("17.99"), usd("59.99"), usd("19.99"), usd("9.99"), fit=90)
    assert found.discount == 10
    assert found.notes[0] == ("score.note.inflated", {"usual": usd("19.99"), "claimed": usd("59.99")})


def test_own_target_adds_a_part_and_lifts_the_limit():
    without = score(usd("5.00"), usd("20.00"), fit=90)
    with_target = score(usd("5.00"), usd("20.00"), fit=90, target=usd("6.00"))
    assert without.value == 79 and with_target.value == 100
    assert [p[0] for p in with_target.parts] == ["discount", "target"]
    assert sum(p[1] for p in with_target.parts) == 100
    # Halfway between the target and 1.5 times the target is worth half.
    assert dict((p[0], p[2]) for p in score(usd("12.50"), usd("20.00"), target=usd("10.00")).parts)["target"] == 50


def test_our_own_record_counts_only_after_thirty_days():
    def parts(days):
        return dict((p[0], p[1]) for p in score(
            usd("10.00"), usd("20.00"), low=usd("10.00"), low_is_all_time=False, days_watched=days).parts)
    assert "low" not in parts(29)
    assert parts(30)["low"] < parts(90)["low"] < parts(180)["low"] == parts(900)["low"] == 64


def test_taste():
    plain = dict(price=usd("10.00"), claimed=usd("40.00"), low=usd("10.00"))
    assert score(**plain, fit=90).value == 100
    assert score(**plain).value == 85 and score(**plain).notes == (("score.note.taste_unknown", {}),)
    assert score(**plain, fit=10, wished=True).value == 100  # they asked for it themselves
    assert score(**plain, fit=0).value == 30


def test_full_price_free_and_missing_numbers():
    assert score(usd("20.00"), usd("20.00"), low=usd("20.00"), fit=90).value == 0  # never on sale: no deal
    assert score(usd("25.00"), usd("20.00"), low=usd("5.00"), fit=90).value == 0
    assert score(usd("20.00"), None, fit=90).value == 0
    free = score(usd("0.00"), usd("20.00"), low=usd("0.00"), fit=90)
    assert (free.value, free.discount, free.reason[0]) == (100, 100, "score.why.free")
    assert score(usd("0.01"), usd("99.99"), fit=90).discount == 99


def test_currencies_never_mix():
    with pytest.raises(CurrencyMismatch):
        score(usd("10.00"), Money(2000, "EUR"))
