# core/two_reads.py - accept a screen number once two reads in a row agree
"""A sprite or banner that covers a number's leading digits leaves a clean but
wrong reading ("61297" as "6.1356", "1.983e9" as "273811"): 4 of 141,773 live
resource panel reads on 2026-12-31, each for one read and each more than 100
times off. A real balance moves far less between two reads a second apart, or
stays at its new value after a purchase."""


class TwoReads:
    """accept(key, value, ts): True when the read of `key` before this one is at
    most `gap_s` old and within `factor` of `value`."""

    def __init__(self, factor=2.0):
        self.factor = float(factor)
        self._last = {}

    def accept(self, key, value, ts, gap_s=5.0):
        before, self._last[key] = self._last.get(key), (float(value), float(ts))
        if before is None or not 0 <= ts - before[1] <= gap_s:
            return False
        return self.close(before[0], value)

    def close(self, a, b):
        """Whether two numbers are within the factor of each other."""
        low, high = sorted((float(a), float(b)))
        return low * self.factor >= high

    def clear(self):
        self._last.clear()
