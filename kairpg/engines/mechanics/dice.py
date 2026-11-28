"""Pure-Python dice roller. No eval(), no randomness surprises.

Grammar (whitespace allowed between tokens):
    dice      := [count] 'd' faces [keep] [modifier]
    count     := 1..MAX_DICE          (default 1)
    faces     := 2..MAX_FACES
    keep      := ('kh' | 'kl') [number]   keep highest/lowest (default 1)
    modifier  := ('+' | '-') integer (abs <= MAX_MODIFIER)

Examples: "1d20", "d20", "2d20+5", "4d6kh3", "4d6kl1", "3d8-2", "1d100 kh1".
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass

MAX_DICE = 100
MAX_FACES = 1000
MAX_MODIFIER = 1000

_PATTERN = re.compile(
    r"""^
    (?P<count>\d*)\s*d\s*(?P<faces>\d+)
    (?:\s*(?P<keep_mode>kh|kl)\s*(?P<keep_num>\d*))?
    (?:\s*(?P<mod_sign>[+-])\s*(?P<mod_num>\d+))?
    \s*$
    """,
    re.IGNORECASE | re.VERBOSE,
)


class DiceError(ValueError):
    pass


@dataclass(frozen=True)
class DiceRoll:
    expression: str
    rolls: tuple[int, ...]
    kept: tuple[int, ...]
    modifier: int

    @property
    def total(self) -> int:
        return sum(self.kept) + self.modifier

    def describe(self) -> str:
        kept_set = set(self.kept)
        parts = []
        dropped = len(self.rolls) - len(self.kept)
        shown = ", ".join(str(r) for r in self.rolls)
        parts.append(f"[{shown}]")
        if dropped:
            parts.append(f"keep {len(self.kept)}")
        if self.modifier:
            parts.append(f"{self.modifier:+d}")
        return f"{self.expression} = {' '.join(parts)} = {self.total}"


def parse(expression: str) -> tuple[int, int, str | None, int, int]:
    """Return (count, faces, keep_mode|None, keep_num, modifier)."""
    text = expression.strip()
    match = _PATTERN.match(text)
    if not match:
        raise DiceError(f"not a valid dice expression: {expression!r}")
    count = int(match.group("count") or 1)
    faces = int(match.group("faces"))
    keep_mode = (match.group("keep_mode") or "").lower() or None
    keep_num = int(match.group("keep_num") or 1) if keep_mode else 0
    modifier = 0
    if match.group("mod_sign"):
        modifier = int(match.group("mod_num"))
        if match.group("mod_sign") == "-":
            modifier = -modifier
    if not 1 <= count <= MAX_DICE:
        raise DiceError(f"dice count must be 1..{MAX_DICE}: {expression!r}")
    if not 2 <= faces <= MAX_FACES:
        raise DiceError(f"die faces must be 2..{MAX_FACES}: {expression!r}")
    if keep_mode and not 1 <= keep_num <= count:
        raise DiceError(f"keep must be 1..{count}: {expression!r}")
    if abs(modifier) > MAX_MODIFIER:
        raise DiceError(f"modifier must be -{MAX_MODIFIER}..{MAX_MODIFIER}: {expression!r}")
    return count, faces, keep_mode, keep_num, modifier


def roll(expression: str, rng: random.Random | None = None) -> DiceRoll:
    """Roll `expression`. Pass a seeded random.Random for deterministic tests."""
    count, faces, keep_mode, keep_num, modifier = parse(expression)
    generator = rng or random
    results = tuple(generator.randint(1, faces) for _ in range(count))
    if keep_mode == "kh":
        kept = tuple(sorted(results, reverse=True)[:keep_num])
    elif keep_mode == "kl":
        kept = tuple(sorted(results)[:keep_num])
    else:
        kept = results
    return DiceRoll(
        expression=" ".join(expression.split()).lower(),
        rolls=results,
        kept=kept,
        modifier=modifier,
    )
