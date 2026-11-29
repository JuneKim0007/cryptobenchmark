"""Ceilings of the host's subprocess steps: a step past its ceiling is one coded error line, never a silent hang."""
import contextlib, subprocess, threading

from cryptobench.shared.errors.coded import Coded

# Seconds. A ceiling only catches a hang, so each is several times the longest real step (docs/timeouts.md).
SECONDS = {
    "adb": 10 * 60,
    "features": 30,
    "install": 60 * 60,
    "instrument": 12 * 60 * 60,
    "case": 60 * 60,
    "gradle": 4 * 60 * 60,
    "compile": 30 * 60,
    "energy": 2 * 60 * 60,
    "analysis": 30 * 60,
}


class StepTimeout(Coded):
    pass


def expired(step, command):
    shown = " ".join(map(str, command))
    return StepTimeout(f"timeout: {step} ran past {SECONDS[step]} s: {shown[:300]}")


def run(step, command, **options):
    try:
        return subprocess.run(command, timeout=SECONDS[step], **options)
    except subprocess.TimeoutExpired:
        raise expired(step, command) from None


@contextlib.contextmanager
def watched(step, process, command):
    """A streamed process: killed at its ceiling, which then raises once its output has ended."""
    fired = threading.Event()

    def kill():
        fired.set()
        process.kill()

    timer = threading.Timer(SECONDS[step], kill)
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        timer.cancel()
    if fired.is_set():
        raise expired(step, command)



def streamed(step, command, out=None, err=None, **options):
    """A process whose stdout lines go to out(line) and stderr lines to err(line) while it runs, both pipes drained at once so neither fills; at its
    ceiling it is killed. Returns the CompletedProcess with both outputs collected, for a caller that logs them once the process has exited."""
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **options)
    collected = {"stdout": [], "stderr": []}

    def drain(name, relay):
        for line in getattr(process, name):
            collected[name].append(line)
            if relay:
                relay(line.rstrip("\n"))
    readers = [threading.Thread(target=drain, args=pair, daemon=True) for pair in (("stdout", out), ("stderr", err))]
    with watched(step, process, command):
        for reader in readers:
            reader.start()
        for reader in readers:
            reader.join()
        process.wait()
    return subprocess.CompletedProcess(command, process.returncode, "".join(collected["stdout"]), "".join(collected["stderr"]))
