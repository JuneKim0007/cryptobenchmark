"""Every command reports a bad input as one `error: ...` line and exit 1, never a traceback."""
from pathlib import Path

import pytest

from cryptobench.shared.errors.glossary import EXITS, exit_of
from cryptobench.shared.log.crypto_log import coded_parts

import perfrepair
from perfrepair.ai.__main__ import main as ai
from perfrepair.app import __main__ as app_command
from perfrepair.app.__main__ import main as app
from perfrepair.data_handler.inbound.__main__ import main as inbound
from perfrepair.grouping.__main__ import main as grouping
from perfrepair.guide.command import main as guide
from perfrepair.repair.__main__ import main as repair
from perfrepair.report.__main__ import main as report
from perfrepair.validation.__main__ import main as validation
from perfrepair.failure import reported
from cryptobench.shared.errors.coded import code_of
from cryptobench.shared.stop.exit_line import exit_line
from cryptobench.shared.settings.bundled import BundledError
from perfrepair.validation.failed import ValidationFailed, require
from cryptobench.shared.catalogue.names import NamesError
from testkit.flows.perf_repair.guide import last_run
from testkit.flows.perf_repair.names import APP
from testkit.flows.perf_repair.recorded import with_results
from testkit.capture import log_records
from testkit.coded import coded_classes
from testkit.compare import Matches

F = Path(__file__).parent / "fixtures" / "results" / "test-api36-00000000" / "manifest.yaml"


def _commands(d: Path):
    run, app_dir = str(d / "run"), str(d)
    return [
        (inbound, ["--device-results", run]),
        (grouping, ["build", "--device-results", run]),
        (grouping, ["assign", "--device-results", run, "--agent", "dry-run"]),
        (grouping, ["report", "--device-results", run]),
        (grouping, ["interop-plan", "--device-results", run]),
        (ai, ["replace", "--device-results", run, "--app", "x", "--agent", "dry-run"]),
        (repair, ["dossier", "--device-results", run, "--app", app_dir]),
        (repair, ["edit", "--device-results", run, "--app", app_dir]),
        (repair, ["harness", "--device-results", run, "--app", "x"]),
        (app, ["--device-results", run, "--app", app_dir]),
        (report, ["app", "--device-results", run, "--app", "x"]),
    ]


@pytest.mark.parametrize("n", range(len(_commands(Path(".")))))
def test_a_bad_input_is_one_error_line_and_its_class_s_exit(n, tmp_path, capsys):
    (tmp_path / "run").mkdir()
    command, argv = _commands(tmp_path)[n]
    code = command(argv)
    err = capsys.readouterr().err
    assert "Traceback" not in err and sum(line.startswith("error: ") for line in err.splitlines()) == 1, err
    [line] = [line for line in err.splitlines() if line.startswith("error: ")]
    assert code == exit_of(coded_parts(line.removeprefix("error: "))[0]) != EXITS["bug"]


def malformed_rows(tmp_path, patch):
    (tmp_path / "manifest.yaml").write_text("{}")
    (tmp_path / "rows.json").write_text("{not json")
    return lambda: validation(["--device-results", str(tmp_path)])


def claude_missing(tmp_path, patch):
    run = tmp_path / "run"
    assert inbound(["--device-results", str(with_results(run))]) == 0
    assert grouping(["build", "--device-results", str(with_results(run))]) == 0
    config = tmp_path / "perfrepair.yaml"
    config.write_text(f"aiGateway: {{use: claude, claude: {{auth: subscription, binary: {tmp_path / 'no-claude'}}}}}\n")
    return lambda: grouping(["assign", "--device-results", str(run), "--perfrepair-config", str(config)])


def guide_claude_fails(tmp_path, patch):
    from perfrepair.ai.runtime.gateway.claude_cli import ClaudeCliError
    from perfrepair.guide import targets

    def failing(g):
        raise ClaudeCliError("not logged in")
    patch.setattr(targets, "DEVICE_LEVEL", (("dossier", failing),))
    (tmp_path / "run").mkdir()
    return lambda: guide(["--app", str(tmp_path), "--device-results", str(tmp_path / "run"), "--agent", "dry-run"])


def bundled_refused(tmp_path, patch):
    def step():
        raise BundledError("wrong_type: g.yaml: providers.bundled, expected a list of {artifact, create, alias?}")
    return lambda: reported(step)


# id, the setup (returns the command), its exit, the stream, the line that says why (matched whole: the stream's first, its last, or any),
# the error event's code, and the fixtures a row asks for
CODED = [
    ("a-malformed-rows-json-is-a-reported-problem", malformed_rows, 1, ("out", 0), r"rows\.json: 1 problem\(s\).*", None),
    ("a-cli-that-cannot-run-is-claude-cli-failed-in-a-model-command", claude_missing, 1, ("err", -1), r"error: claude_cli_failed: cannot run .*", None,
     ("asked_by_model",)),
    ("the-guide-stops-on-claude-cli-failed", guide_claude_fails, 1, ("err", None), r".*claude_cli_failed.*", None),
    ("a-failed-validator-is-one-error-event-with-its-code", lambda t, p: lambda: reported(lambda: require("items", ["bad row"])), 1, ("err", None),
     r".*items: 1 problem\(s\).*", "artifact_invalid"),
    ("a-refused-bundled-list-is-a-coded-error-not-a-bug", bundled_refused, 78, ("err", 0),
     r"error: wrong_type: g\.yaml: providers\.bundled, expected a list of \{artifact, create, alias\?\}", None),
]


@pytest.mark.parametrize("setup, code, stream, line, event, fixtures", [pytest.param(*row[1:6], (row + ((),))[6], id=row[0]) for row in CODED])
def test_coded_failure(request, tmp_path, monkeypatch, capsys, setup, code, stream, line, event, fixtures):
    for name in fixtures:
        request.getfixturevalue(name)
    command = setup(tmp_path, monkeypatch)
    capsys.readouterr()
    with log_records("events") as events:
        assert command() == code
    printed = getattr(capsys.readouterr(), stream[0])
    lines = printed.splitlines()
    assert (Matches(line) in lines if stream[1] is None else lines[stream[1]] == Matches(line)) and "bug" not in printed and "Traceback" not in printed, printed
    if event:
        assert [e.data["code"] for e in events if e.event == "error"] == [event]


@pytest.mark.parametrize("error, code", [(ValidationFailed("items", ["x"]), "artifact_invalid"), (ValueError("items: not a code"), None),
                                         (ValueError("journal_unreadable: not raised through a coded type"), None)],
                         ids=["a-failed-validator-carries-artifact-invalid", "words-are-no-code", "a-code-in-an-uncoded-type-is-none"])
def test_code_of(error, code):
    assert code_of(error) == code


def no_names(patch, tmp_path):
    def load():
        raise NamesError("names_schema: x")
    patch.setattr(app_command.Names, "load", load)
    return APP


def no_app(_patch, tmp_path):
    (tmp_path / "empty").mkdir()
    return tmp_path / "empty"


# id, the app (given monkeypatch and the test's folder) -> the exit, the records (event, code) and run_end's outcome
@pytest.mark.parametrize("app_of, ended", [(no_app, (2, [("error", "not_android_project")], "failed")), (no_names, (65, [("error", "names_schema")], "failed"))])
def test_the_app_command_s_own_refusals(tmp_path, monkeypatch, app_of, ended):
    device = with_results(tmp_path / "d")
    assert inbound(["--device-results", str(device)]) == 0
    code = app(["--device-results", str(device), "--app", str(app_of(monkeypatch, tmp_path))])
    run = last_run(device)
    assert (code, [(e["event"], e["data"].get("code")) for e in run if e["event"] in ("log", "error", "bug") and e["data"].get("code")
                   and e["outcome"] == "error"], run[-1]["outcome"]) == ended


@pytest.mark.parametrize("known", coded_classes(Path(perfrepair.__file__).parent))
def test_a_coded_class_is_its_own_line(known, capsys):
    assert exit_line(known("some_code: a  spaced   message")) == 1
    assert capsys.readouterr() == ("", "error: some_code: a  spaced   message\n")
