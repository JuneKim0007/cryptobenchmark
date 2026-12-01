"""run_logged: each knob does what the kit says, read back through the Logged it returns."""
import logging
import os
import stat

import pytest

from cryptobench.shared.log import attach as log_attach
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.log.emit import emit
from cryptobench.shared.log.levels import CRYPTO_DEBUG, CRYPTO_INFO
from testkit.logs import run_logged

pytestmark = pytest.mark.isolated_logging(log_attach.LIBRARY_ROOT)


def line(_bind):
    process_log.crypto_log(CRYPTO_INFO, None, "a line")
    process_log.coded("energy_failed: x")


def bound_late(bind):
    process_log.crypto_log(CRYPTO_DEBUG, None, "before")
    bind()


def raises(_bind):
    raise KeyError("k")


def ends(run):
    return [e for e in run.events if e["event"] == "run_end"]


@pytest.mark.parametrize("script, knobs, check", [
    (line, {}, lambda run: "[info] a line" in run.text and run.out.startswith("a line\n") and run.problems == ["energy_failed: x"]),
    (line, {"argv": ("-q",)}, lambda run: run.out == "" and "[info] a line" in run.text),
    (line, {"bound": "never"}, lambda run: run.text == [] and not (run.folder / "log").exists()),
    (bound_late, {"bound": "by-script"}, lambda run: "[debug] before" in run.text),
    (line, {"unwritable": True}, lambda run: run.err.startswith("warning: log_unwritable: ") and stat.S_IMODE(run.folder.stat().st_mode) == 0o700),
    (lambda bind: [emit("x", f"s{n}", "end") for n in range(3)] and bind(), {"bound": "by-script", "buffer_limit": 1},
     lambda run: any(e["data"].get("code") == "log_dropped" for e in run.events)),
    (lambda _b: process_log.data("results", "/r"), {"stdout": "closed"}, lambda run: run.out == "" and run.raised is None),
    (line, {"problems": False}, lambda run: run.problems is None),
    (line, {"outcome": "failed"}, lambda run: [e["outcome"] for e in ends(run)] == ["failed"]),
    (lambda _b: process_log.crypto_log(CRYPTO_INFO, None, os.environ["KIT_KNOB"]), {"env": {"KIT_KNOB": "set"}},
     lambda run: "[info] set" in run.text and "KIT_KNOB" not in os.environ),
    (lambda _b: emit("x", "z", "end"), {"views": (("ends.log", lambda e: e.step if e.event == "end" else None),)},
     lambda run: (run.folder / "ends.log").read_text() == "z\n"),
    (line, {"before": lambda: logging.getLogger(f"{log_attach.LIBRARY_ROOT}.k").debug("first")},
     lambda run: run.text.index("[debug] first") < run.text.index("[info] a line")),
    (raises, {}, lambda run: isinstance(run.raised, KeyError) and ends(run)[0]["outcome"] == "failed"),
], ids=["default-folder-first", "argv", "bound-never", "bound-by-script", "unwritable-restored", "buffer-limit", "stdout-closed", "no-problems",
        "outcome", "env-only-during-the-run", "views", "before-the-run", "raised-kept"])
def test_run_logged(script, knobs, check, tmp_path):
    assert check(run_logged(tmp_path, script, **knobs))
