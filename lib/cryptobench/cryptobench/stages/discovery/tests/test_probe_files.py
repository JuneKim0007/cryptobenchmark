"""Which capture and trial a probe run reads: the one it added (whatever the device clock), the trial of the same stamp only, the host's
as ProbeKt printed it, its own after a publish into a kept discovery; anything else is missing_file."""
import pytest

from cryptobench.shared.errors.failures import CommandError
from cryptobench.stages.discovery.probe import files as capture_files

OLD, NEW = "20270101T000000Z", "20260301T000000Z"


def write(directory, stamp, trial=True):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"probe_{stamp}.yaml").write_text("x")
    if trial:
        (directory / f"trial_{stamp}.yaml").write_text("x")
    return directory


def clock_behind(t):
    before = capture_files.stamped(write(t, OLD))
    return capture_files.added(write(t, NEW), before)


def located(t):
    write(write(t / "discovery", OLD), NEW)
    found = capture_files.located(t, f"probe_{NEW}.yaml")
    return found.capture, found.trial, found.files["probe"]


# id, the call on a tmp folder, its value (paths relative to the folder) or the refusal's code
ROWS = [
    ("clock-behind", clock_behind, (f"probe_{NEW}.yaml", f"trial_{NEW}.yaml")),
    ("trial-same-stamp-only", lambda t: capture_files.pair(write(write(t, OLD), NEW, trial=False) / f"probe_{NEW}.yaml"), "missing_file"),
    ("no-capture-added", lambda t: capture_files.added(t, capture_files.stamped(write(t, NEW))), "missing_file"),
    ("host-printed", lambda t: capture_files.printed([str(write(write(t, OLD), NEW) / f"probe_{NEW}.yaml"), str(t / f"trial_{NEW}.yaml"),
                                                       "/c/inventory.yaml"], t)[:1], (f"probe_{NEW}.yaml",)),
    ("located-after-publish", located, (f"discovery/probe_{NEW}.yaml", f"discovery/trial_{NEW}.yaml", f"discovery/probe_{NEW}.yaml")),
]


@pytest.mark.parametrize("call, expected", [pytest.param(*row[1:], id=row[0]) for row in ROWS])
def test_capture_pair(tmp_path, call, expected):
    if isinstance(expected, str):
        with pytest.raises(CommandError) as refused:
            call(tmp_path)
        assert refused.value.code == expected
    else:
        assert tuple(p.relative_to(tmp_path).as_posix() for p in call(tmp_path)) == expected
