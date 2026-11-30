"""Perfetto and tracebox processes on the device: every one but those a caller still runs stopped, as Jetpack's own clean-up would."""
from cryptobench.shared.log.crypto_log import process_log


def stale_stopped(device, running=()):
    """A crashed case's or run's session is stopped; one another user runs is one notice."""
    stale = [pid for pid in device.shell("pidof perfetto tracebox || true").split() if pid.isdigit() and pid not in running]
    if not stale:
        return
    stopped(device, stale)
    process_log.coded(f"stale_session_stopped: {len(stale)} ({', '.join(stale)})")
    # kill -0 fails on another user's process too, so the wait ends while it still runs
    for pid in device.shell(" ".join(f"[ -d /proc/{pid} ] && echo {pid};" for pid in stale) + " true").split():
        process_log.crypto_log(None, "stale_session_kept", f"perfetto {pid} is not the shell user's; it runs on beside the case")


def stopped(device, pids):
    device.shell(f"kill {' '.join(pids)}; " + "; ".join(f"while kill -0 {pid} 2>/dev/null; do sleep 0.2; done" for pid in pids))
