"""Rail counters are cumulative microjoules; a window edge between polls is interpolated linearly."""
from bisect import bisect_left
from statistics import median


class Uncovered(ValueError):
    pass


class EmptyWindow(ValueError):
    pass


def located(samples, ts):
    """The sample times and the index of the first sample at or after ts; Uncovered outside them."""
    times = [t for t, _ in samples]
    if not samples or ts < times[0] or ts > times[-1]:
        raise Uncovered(f"uncovered: {ts} outside the rail samples [{times[0] if times else '-'}, {times[-1] if times else '-'}]")
    return times, bisect_left(times, ts)


def at(samples, ts):
    times, i = located(samples, ts)
    if times[i] == ts:
        return samples[i][1]
    (t0, v0), (t1, v1) = samples[i - 1], samples[i]
    return v0 + (v1 - v0) * (ts - t0) / (t1 - t0)


def between(samples, start, end):
    if end < start:
        raise EmptyWindow(f"empty_window: end {end} before start {start}")
    return at(samples, end) - at(samples, start)


def polls_inside(samples, start, end):
    return sum(1 for t, _ in samples if start <= t <= end)


def spacing(samples, start, end):
    """(poll, edge, widest) over the samples that span [start, end]: their median step, the widest step around either edge, the widest step."""
    (times, i), (_, j) = located(samples, start), located(samples, end)
    steps = [b - a for a, b in zip(times[max(i - 1, 0):j], times[max(i - 1, 0) + 1:j + 1])]
    if not steps:
        return 0, 0, 0
    around = lambda k, ts: 0 if k == 0 or times[k] == ts else times[k] - times[k - 1]
    return median(steps), max(around(i, start), around(j, end)), max(steps)


def whole(samples):
    return samples[-1][1] - samples[0][1] if len(samples) > 1 else 0.0
