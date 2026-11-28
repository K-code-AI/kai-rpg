"""Dice parser: exhaustive. The math is the core rule — Python owns it."""
import random

import pytest

from kairpg.engines.mechanics.dice import (
    MAX_DICE,
    MAX_FACES,
    DiceError,
    DiceRoll,
    parse,
    roll,
)


# ---- parse -------------------------------------------------------------------

@pytest.mark.parametrize("expr,count,faces,mode,keep,mod", [
    ("1d20", 1, 20, None, 0, 0),
    ("d20", 1, 20, None, 0, 0),
    ("2d6", 2, 6, None, 0, 0),
    ("2d20+5", 2, 20, None, 0, 5),
    ("3d8-2", 3, 8, None, 0, -2),
    ("4d6kh3", 4, 6, "kh", 3, 0),
    ("4d6kh", 4, 6, "kh", 1, 0),
    ("4d6kl1", 4, 6, "kl", 1, 0),
    ("2d20 kh1 +7", 2, 20, "kh", 1, 7),
    ("D100", 1, 100, None, 0, 0),
    ("1d1000", 1, 1000, None, 0, 0),
])
def test_parse_valid(expr, count, faces, mode, keep, mod):
    assert parse(expr) == (count, faces, mode, keep, mod)


@pytest.mark.parametrize("expr", [
    "", " ", "20", "d", "d0", "d1", "0d20", "1d0", "1d1",
    f"{MAX_DICE + 1}d20", f"1d{MAX_FACES + 1}",
    "2d20kh0", "2d20kh3",          # keep must be 1..count
    "1d20++5", "1d20+05x", "1d20kh1kh2", "1d20+5+5",
    "2d20 * 3", "d20!explo", "help me", "1d20kh1.5", "--1d20", "1.5d6", "; DROP TABLE dice",
])
def test_parse_rejects(expr):
    with pytest.raises(DiceError):
        parse(expr)


def test_modifier_bound():
    parse(f"1d20+{1000}")
    with pytest.raises(DiceError):
        parse("1d20+1001")


# ---- roll ----------------------------------------------------------------------

def test_roll_ranges():
    rng = random.Random(1234)
    for _ in range(200):
        r = roll("2d6", rng)
        assert len(r.rolls) == 2
        assert all(1 <= v <= 6 for v in r.rolls)
        assert r.total == sum(r.rolls)


def test_roll_with_modifier():
    r = roll("1d2+5", rng=random.Random(0))
    assert r.modifier == 5 and r.total == r.kept[0] + 5
    neg = roll("1d2-2", rng=random.Random(0))
    assert neg.modifier == -2 and neg.total == neg.kept[0] - 2


def test_keep_highest():
    rng = random.Random(7)
    for _ in range(100):
        r = roll("4d6kh3", rng)
        assert len(r.kept) == 3
        assert set(r.kept) <= set(r.rolls)
        # kept must be the three highest
        assert sorted(r.kept, reverse=True) == sorted(r.rolls, reverse=True)[:3]


def test_keep_lowest():
    rng = random.Random(99)
    for _ in range(100):
        r = roll("4d6kl1", rng)
        assert len(r.kept) == 1
        assert r.kept[0] == min(r.rolls)


def test_seeded_determinism():
    a = roll("4d6kh3", random.Random(42))
    b = roll("4d6kh3", random.Random(42))
    assert a.rolls == b.rolls and a.total == b.total
    c = roll("4d6kh3", random.Random(43))
    assert isinstance(c.rolls, tuple)


def test_total_bounds_2d20():
    rng = random.Random(2024)
    totals = {roll("2d20+3", rng).total for _ in range(2000)}
    assert min(totals) >= 5 and max(totals) <= 43


# ---- describe / model ----------------------------------------------------------

def test_describe_shapes():
    r = DiceRoll("2d20+5", (17, 3), (17, 3), 5)
    d = r.describe()
    assert "2d20+5" in d and "= 25" in d
    k = DiceRoll("4d6kh3", (4, 2, 6, 1), (6, 4, 2), 0)
    assert "keep 3" in k.describe()


def test_expression_normalized():
    r = roll("  D20  KH 1 ", rng=random.Random(5))
    assert r.expression == "d20 kh 1"
