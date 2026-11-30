"""Expected values a table row compares against when the exact number is not the point: a rate or score inside its bounds."""
import math
import re


class Band:
    """Equal to any number in [lo, hi]; a failing row shows the number and the bounds."""

    def __init__(self, lo=-math.inf, hi=math.inf):
        self.lo, self.hi = lo, hi

    def __eq__(self, other):
        if isinstance(other, bool) or not isinstance(other, (int, float)):
            return NotImplemented
        return self.lo <= other <= self.hi

    def __repr__(self):
        return f"Band[{self.lo}, {self.hi}]"


class Matches:
    """Equal to a str the pattern matches whole: a refusal pinned by its words where a path or a digest varies."""

    def __init__(self, pattern):
        self.pattern = pattern

    def __eq__(self, other):
        return isinstance(other, str) and re.fullmatch(self.pattern, other, re.S) is not None

    def __repr__(self):
        return f"Matches({self.pattern!r})"
