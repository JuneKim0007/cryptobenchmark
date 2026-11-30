"""A device whose adb transport is lost mid-run: a bounded wait polling adb get-state, then the step again; past the bound, or after
SAME_CASE_LOSSES losses of one case in a row, the run stops."""
from cryptobench.shared.device.adb import DeviceLost
from cryptobench.shared.errors.coded import Coded
from cryptobench.shared.wait.until import until
from cryptobench.shared.log.crypto_log import process_log

WAIT_MINUTES, POLL_SECONDS = 60, 10   # the defaults of pipeline.py --reconnect-wait-minutes and --reconnect-poll-seconds
SAME_CASE_LOSSES = 3
SECONDS_PER_MINUTE = 60


class DeviceGone(Coded):
    """Ends the run; never a DeviceLost, which the session waits out."""


class Reconnect:
    """Once gone, every later loss stops at once, so closing hooks never wait the bound again."""

    def __init__(self, device, wait_seconds, poll_seconds):
        self.device, self.wait, self.poll, self.gone = device, wait_seconds, poll_seconds, None

    @classmethod
    def of(cls, device, options):
        minutes = WAIT_MINUTES if options.reconnect_wait_minutes is None else options.reconnect_wait_minutes
        poll = POLL_SECONDS if options.reconnect_poll_seconds is None else options.reconnect_poll_seconds
        return cls(device, minutes * SECONDS_PER_MINUTE, poll)

    def line(self):
        return f"a lost adb transport is waited for up to {self.wait // SECONDS_PER_MINUTE} min, adb get-state every {self.poll} s"

    def back(self, lost, step, case=None, in_a_row=0):
        """Returns once adb get-state says device again; DeviceGone past the bound, or once case has lost it in_a_row times."""
        if self.gone:
            raise DeviceGone(self.gone) from lost
        if in_a_row >= SAME_CASE_LOSSES:
            self.gone = f"device_unstable: {case}: lost {in_a_row} times in a row; check the cable or the case"
            raise DeviceGone(self.gone) from lost
        process_log.coded(f"device_waiting: {lost}; waiting up to {self.wait} s for adb get-state to say device")
        waited = until(self.device.state, lambda state: state == "device", self.poll, self.wait)
        if waited.met:
            process_log.coded(f"device_back: after {waited.seconds:.0f} s; {step} again")
            return
        self.gone = f"{lost}; not back after {waited.seconds:.0f} s (adb get-state: {waited.value or 'no answer'}); run stopped"
        raise DeviceGone(self.gone) from lost

    def retried(self, step, label):
        while True:
            try:
                return step()
            except DeviceLost as lost:
                self.back(lost, label)


class Off:
    """No wait: a lost device ends the step as any device error does."""

    def back(self, lost, _step, _case=None, _in_a_row=0):
        raise lost

    def retried(self, step, _label):
        return step()
