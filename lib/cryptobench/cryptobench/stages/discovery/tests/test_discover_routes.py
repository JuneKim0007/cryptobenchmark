"""discover's routes on the host with a faked ProbeKt and ConfigureKt: published under the device id, staged, in place (overwrite clears
the old discovery); a failure after the capture keeps the stage and its log under <unit>/failed/<stamp>/, one before it keeps nothing."""
import pathlib
import re
import types

import pytest

from cryptobench.shared import paths
from cryptobench.shared.device.identity import device_id
from cryptobench.shared.errors.failures import CommandError
from cryptobench.shared.log import attach as log_attach
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.stages.discovery import discover, publish
from testkit.capture import log_records
from testkit.fakes.device import RUNTIME
from testkit.fakes.gradle import fake_gradle
from testkit.files import yaml_file

STAMP = "20260101T000000Z"
OPTIONS = types.SimpleNamespace(discovery="overwrite", stacktrace=False, stream=False)
UNIT = device_id(RUNTIME)
PROBED = [f"discovery/probe_{STAMP}.yaml", f"discovery/trial_{STAMP}.yaml"]
CONFIGURED = ["configuration/effective.yaml", "configuration/inventory.yaml"]
WRITTEN = sorted(CONFIGURED + PROBED + ["discovery/unidentified.yaml"])
FILES = ["probe", "trial", "unidentified", "inventory", "effective"]
WROTE = [("discovery", f"probe_{STAMP}.yaml"), ("discovery", f"trial_{STAMP}.yaml"), ("configuration", "effective.yaml")]
LABELS = ["results_in_temp", "config", "wrote", "wrote", "wrote", "probe_counted", "catalogue_identified", "config_summary", "took"]


def probe_kt(capture=True, trial=True):
    def answer(arguments):
        discovery = pathlib.Path(arguments.split()[0])
        if not capture:
            raise CommandError("probe_failed: the host JVM stopped")
        written = [discovery / f"probe_{STAMP}.yaml"]
        yaml_file(written[0], {"schemaVersion": 1, "runtime": RUNTIME, "providers": []})
        if trial:
            written.append(discovery / f"trial_{STAMP}.yaml")
            written[1].write_text("schemaVersion: 1\n")
        return [str(p) for p in written]
    return answer


def configure_kt(refuse=False):
    def answer(arguments):
        assert arguments.endswith(" --host")
        configured = pathlib.Path(arguments.split()[2])
        if refuse:
            (configured / "report.yaml").write_text("schemaVersion: 1\nskipped: []\n")
            raise CommandError("nothing_selected: 0 includes, 0 skips; see report.yaml")
        (configured / "effective.yaml").write_text("schemaVersion: 1\nproviders: {}\n")
        (configured / "inventory.yaml").write_text("schemaVersion: 1\n")
        return [str(configured / "effective.yaml")]
    return answer


ROUTES = {
    "published": lambda t: publish.discover_published(OPTIONS, t / "global.yaml", None, t / "results", [])[1],
    "staged": lambda t: publish.discover_staged(OPTIONS, t / "global.yaml", None, t / "root", t / "stage", []),
    "in_place": lambda t: discover.discover_in_place(OPTIONS, t / "global.yaml", None, t / "unit", []),
}


def listed(root):
    """Every file under root but the run's logs, the device id and a failed run's stamp as words."""
    files = (re.sub(rf"/{paths.FAILED}/[^/]+/", f"/{paths.FAILED}/<stamp>/", p.relative_to(root).as_posix()).replace(UNIT, "<unit>")
             for p in root.rglob("*") if p.is_file())
    return sorted(f for f in files if not f.endswith(paths.UNIT_CRYPTO_LOG) and "/log/" not in f)


def under(folder, files):
    return [f"{folder}/{f}" for f in files]


# id, route, ProbeKt, ConfigureKt, files there before, the refusal's pattern, the files after, the found files' folder
ROWS = [
    ("published", "published", probe_kt(), configure_kt(), {}, None, under("results/<unit>", WRITTEN), "results/<unit>"),
    ("staged", "staged", probe_kt(), configure_kt(), {}, None, under("stage", WRITTEN), "stage"),
    ("in-place-overwrite", "in_place", probe_kt(), configure_kt(), {"unit/discovery/probe_20250101T000000Z.yaml": "{}\n"}, None,
     under("unit", WRITTEN), "unit"),
    ("configure-refused-kept-under-failed", "published", probe_kt(), configure_kt(refuse=True),
     {"results/<unit>/manifest.yaml": "earlier\n", "results/<unit>/configuration/x": ""}, "^nothing_selected: ",
     ["results/<unit>/configuration/x", "results/<unit>/manifest.yaml"]
     + under(f"results/<unit>/{paths.FAILED}/<stamp>", PROBED + ["configuration/report.yaml"]), None),
    ("fail-before-capture-keeps-nothing", "published", probe_kt(capture=False), configure_kt(), {"results/.keep": ""}, "^probe_failed: ",
     ["results/.keep"], None),
    ("capture-without-trial-kept", "published", probe_kt(trial=False), configure_kt(), {}, "^missing_file: .*trial_",
     under(f"results/<unit>/{paths.FAILED}/<stamp>", [f"discovery/probe_{STAMP}.yaml"]), None),
]


@pytest.mark.isolated_logging("cryptobench")
@pytest.mark.parametrize("route, probe, configure, before, refused, after, found_in", [pytest.param(*row[1:], id=row[0]) for row in ROWS])
def test_discover_route(tmp_path, monkeypatch, route, probe, configure, before, refused, after, found_in):
    fake_gradle(monkeypatch, ProbeKt=probe, ConfigureKt=configure)
    for name, text in before.items():
        (tmp_path / name.replace("<unit>", UNIT)).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name.replace("<unit>", UNIT)).write_text(text)
    log_attach.attach("cryptobench", ())
    with log_attach.command_run(), log_records("lines") as lines:
        process_log.coded("results_in_temp: before the folder is known")
        if refused:
            with pytest.raises(CommandError, match=refused):
                ROUTES[route](tmp_path)
        else:
            found = ROUTES[route](tmp_path)
    assert listed(tmp_path) == sorted(after)
    for kept in (tmp_path / "results" / UNIT / paths.FAILED).glob("*"):
        assert "results_in_temp" in (kept / paths.UNIT_CRYPTO_LOG).read_text()
    if before.get("results/<unit>/manifest.yaml"):
        assert (tmp_path / "results" / UNIT / "manifest.yaml").read_text() == before["results/<unit>/manifest.yaml"]
    if found_in:
        folder = tmp_path / found_in.replace("<unit>", UNIT)
        assert (found.discovery, found.effective, found.capture, found.trial, list(found.files)) == (
            folder / "discovery", folder / "configuration/effective.yaml", folder / f"discovery/probe_{STAMP}.yaml",
            folder / f"discovery/trial_{STAMP}.yaml", FILES)
        said = [line.split(":", 1) for line in lines]
        published = route == "published"
        assert [label for label, _ in said] == LABELS + (["results"] if published else [])
        tail = lines[-3:] if published else lines[-2:] + [None]
        assert (lines[1], tail[0], tail[1].startswith("took:      discover and configure in "), tail[2]) == (
            f"config:    {tmp_path / 'global.yaml'}", "config_summary: 0 entries, 0 skipped, 0 warnings", True,
            f"results:   {folder}" if published else None)
        # a published run wrote into its stage, which the publish moved away
        wrote = [pathlib.Path(text.strip()) for label, text in said if label == "wrote"]
        where = [(p.relative_to(tmp_path / "results").parts[0].startswith(discover.results_layout.STAGING_PREFIX), p.exists(),
                  p.relative_to(tmp_path / "results").parts[1:]) if published else (False, True, p.relative_to(folder).parts) for p in wrote]
        assert where == [(published, not published, rel) for rel in WROTE]
