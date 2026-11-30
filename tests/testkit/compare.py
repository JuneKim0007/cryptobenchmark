"""Expected values a table row compares against when the exact number is not the point: a rate or score inside its bounds."""
import math


class Band:
    """Equal to any number in [lo, hi]; a failing row shows the number and the bounds."""

    def __init__(self, lo=-math.inf, hi=math.inf):
        self.lo, self.hi = lo, hi

    def __eq__(self, other):
        return other is not None and self.lo <= other <= self.hi

    def __repr__(self):
        return f"Band[{self.lo}, {self.hi}]"
