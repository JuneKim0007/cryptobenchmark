"""A fake clock: sleeping advances now and calls on_sleep, each reading advances it by tick; handed a monkeypatch, it is until's system clock
for the test."""
from cryptobench.shared.wait import until


class FakeClock:
    def __init__(self, monkeypatch=None, on_sleep=lambda _seconds: None, tick: float = 0.0):
        self.now, self.slept, self.on_sleep, self.tick = 0.0, [], on_sleep, tick
        if monkeypatch is not None:
            monkeypatch.setattr(until, "SYSTEM", self)

    def monotonic(self):
        self.now += self.tick
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds
        self.on_sleep(seconds)
