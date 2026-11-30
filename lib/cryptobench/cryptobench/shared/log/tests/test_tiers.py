"""Tiers: every code has one from its kind and the exception list; a line's tier, and which target keeps it at every verbosity."""
import json
import logging
import re
import sys

import pytest

from cryptobench.shared.errors.glossary import codes
from cryptobench.shared.log import attach as log_attach
from cryptobench.shared.log import tiers
from cryptobench.shared.log.attach import attach, command_run
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.log.emit import LOGGER
from cryptobench.shared.log.flags import LEVEL_ENV, add_log_flags, apply_log_flags
from cryptobench.shared.log.levels import CRYPTO_DEBUG, CRYPTO_ERROR, CRYPTO_INFO, CRYPTO_NOTICE, CRYPTO_WARN, KINDS
from cryptobench.shared.log.problems import kept_in
from cryptobench.shared.log.stdout import RESULTS
from cryptobench.shared.log.tty import TTY, set_tty_level
from cryptobench.shared.paths import UNIT_CRYPTO_LOG, RunTree

ROOT = log_attach.LIBRARY_ROOT


@pytest.fixture(autouse=True)
def restored(monkeypatch):
    monkeypatch.delenv(LEVEL_ENV, raising=False)
    levels = (TTY.level, LOGGER.level, logging.getLogger(ROOT).level)
    handlers = (list(LOGGER.handlers), list(logging.getLogger(ROOT).handlers))
    yield
    log_attach.SINK.close()
    TTY.level, LOGGER.level, logging.getLogger(ROOT).level = levels
    LOGGER.handlers[:], logging.getLogger(ROOT).handlers[:] = handlers


def test_every_code_has_a_tier_and_a_written_tier_is_a_stored_one_its_kind_would_not_give():
    assert {tiers.tier_of(code) for code in codes()} == {tiers.VERY_IMPORTANT, tiers.IMPORTANT} <= tiers.STORED
    assert {entry["kind"] for entry in codes().values()} <= set(KINDS)
    written = {code: entry["tier"] for code, entry in codes().items() if "tier" in entry}
    assert set(written.values()) <= tiers.STORED and all(KINDS[codes()[code]["kind"]][1] != tier for code, tier in written.items())


def test_a_code_s_tier_follows_its_kind_unless_it_is_an_exception():
    assert [tiers.tier_of(code) for code in ("case_failed", "output_kept", "short_window", "run_superseded", "case_skipped", "check_ok",
                                             "worker_started")] == [tiers.VERY_IMPORTANT, tiers.VERY_IMPORTANT, tiers.VERY_IMPORTANT,
                                                                    tiers.IMPORTANT, tiers.VERY_IMPORTANT, tiers.IMPORTANT, tiers.IMPORTANT]
    assert KINDS[codes()["worker_started"]["kind"]][0] == CRYPTO_DEBUG


def test_a_line_s_tier():
    assert tiers.of_line("check_ok", CRYPTO_ERROR) == tiers.VERY_IMPORTANT
    assert tiers.of_line(None, CRYPTO_DEBUG) == tiers.of_line("prose", CRYPTO_INFO) == tiers.IMPORTANT
    assert tiers.of_line("short_window", CRYPTO_NOTICE) == tiers.VERY_IMPORTANT
    assert (tiers.progress(CRYPTO_INFO), tiers.progress(CRYPTO_DEBUG)) == (tiers.SLIGHTLY_DECORATIVE, tiers.DECORATIVE)


def test_a_go_on_line_is_capped_at_warn_and_error_stays_the_failure(capsys):
    process_log.coded("temperature_unreadable: a: no skin sensor")
    process_log.coded("not_supported: Cipher X")
    process_log.coded("prose a person should act on")
    process_log.crypto_log(CRYPTO_ERROR, "refused_plan", "metrics")
    out, err = capsys.readouterr()
    assert out == "warning: temperature_unreadable: a: no skin sensor\nwarning: not_supported: Cipher X\nwarning: prose a person should act on\n"
    assert err == "error: refused_plan: metrics\n"


def every_tier():
    """One line of each form, each level: what a run logs."""
    process_log.crypto_log(CRYPTO_ERROR, "refused_plan", "the failure")
    process_log.coded("output_kept: f: permission denied")
    process_log.coded("short_window: a: 1 s")
    process_log.coded("run_superseded: x moved")
    process_log.crypto_log(None, "worker_started", "pipeline.py")
    process_log.crypto_log(CRYPTO_INFO, None, "an uncoded line")
    process_log.crypto_log(CRYPTO_DEBUG, None, "an uncoded debug line")
    process_log.progress("measure", "one process per case")
    process_log.progress("gate", "a poll", CRYPTO_DEBUG)
    process_log.data(RESULTS, "/r")
    process_log.adopt("warning: reuse_refused: key differs\nreused: probe.yaml\n")


def files(folder):
    text = [re.sub(r"^\S+ ", "", line) for line in (folder / UNIT_CRYPTO_LOG).read_text().splitlines()]
    events = [{k: v for k, v in json.loads(line).items() if k not in ("ts", "run", "durationMs")}
              for line in RunTree(folder).log.events.read_text().splitlines()]
    return [line for line in text if " run " not in line], [e for e in events if e["event"] == "log"]


def flagged(*argv):
    import argparse
    parser = argparse.ArgumentParser()
    add_log_flags(parser)
    return apply_log_flags(parser.parse_args(argv))


@pytest.mark.parametrize("argv, shown", [
    (("-q",), ["error: refused_plan: the failure", "results:   /r"]),
    (("--log-level", "warn"), ["error: refused_plan: the failure", "warning: output_kept: f: permission denied", "results:   /r"]),
    ((), ["error: refused_plan: the failure", "warning: output_kept: f: permission denied", "notice: short_window: a: 1 s",
          "notice: run_superseded: x moved", "an uncoded line", "measure:   one process per case", "results:   /r",
          "notice: reuse_refused: key differs", "reused: probe.yaml"]),
    (("-v",), ["error: refused_plan: the failure", "warning: output_kept: f: permission denied", "notice: short_window: a: 1 s",
               "notice: run_superseded: x moved",
               "debug: worker_started: pipeline.py", "an uncoded line", "debug: an uncoded debug line", "measure:   one process per case",
               "debug: gate:      a poll", "results:   /r", "notice: reuse_refused: key differs", "reused: probe.yaml"]),
])
def test_the_flag_moves_the_terminal_and_never_the_files_or_the_problems(tmp_path, capsys, argv, shown):
    flagged(*argv)
    attach(ROOT, ())
    with command_run(), kept_in([]) as problems:
        attach(ROOT, (), tmp_path)
        every_tier()
    out, err = capsys.readouterr()
    assert sorted(out.splitlines() + err.splitlines()) == sorted(shown)
    text, events = files(tmp_path)
    assert text == ["[error] refused_plan: the failure", "[warn] output_kept: f: permission denied", "[notice] short_window: a: 1 s",
                    "[notice] run_superseded: x moved",
                    "[debug] worker_started: pipeline.py", "[info] an uncoded line", "[debug] an uncoded debug line", "[info] results:   /r",
                    "[notice] reuse_refused: key differs", "[info] reused: probe.yaml"]
    assert [e["data"]["code"] for e in events] == ["refused_plan", "output_kept", "short_window", "run_superseded", "worker_started", None, None,
                                                   "results", "reuse_refused", "reused"]
    assert problems == ["refused_plan: the failure", "output_kept: f: permission denied", "short_window: a: 1 s"]


def test_the_parent_s_level_is_the_flag_s(monkeypatch):
    monkeypatch.setenv(LEVEL_ENV, "warn")
    assert flagged() == flagged("--log-level", "warn") == CRYPTO_WARN
    monkeypatch.setenv(LEVEL_ENV, "debug")
    assert flagged() == flagged("--verbose") == CRYPTO_DEBUG


def test_across_a_parser_and_its_subcommand_the_last_flag_wins():
    from cryptobench.shared.log.flags import LogParser
    parser = LogParser()
    parser.add_subparsers(dest="command").add_parser("run")
    assert (parser.parse_args(["-q", "run", "-v"]).log_level, parser.parse_args(["-v", "run", "-q"]).quiet) == ("debug", True)


def test_once_the_files_fail_a_very_important_line_the_threshold_hides_reaches_stderr(tmp_path, capsys):
    set_tty_level(CRYPTO_ERROR)
    attach(ROOT, ())
    with command_run():
        tmp_path.chmod(0o500)
        try:
            attach(ROOT, (), tmp_path)
            process_log.coded("run_superseded: x moved")
            process_log.coded("short_window: a: 1 s")
            process_log.progress("measure", "a progress line")
            process_log.coded("run_superseded: y moved")
        finally:
            tmp_path.chmod(0o700)
    out, err = capsys.readouterr()
    assert out == "" and err.splitlines()[0].startswith("warning: log_unwritable: ")
    assert err.splitlines()[1:] == ["notice: short_window: a: 1 s"]


def test_a_closed_stdout_ends_no_run(tmp_path, monkeypatch):
    class Closed:
        def write(self, _text):
            raise BrokenPipeError(32, "Broken pipe")

        def flush(self):
            raise BrokenPipeError(32, "Broken pipe")
    attach(ROOT, ())
    monkeypatch.setattr(logging, "raiseExceptions", False)
    real, sys.stdout = sys.stdout, Closed()
    try:
        with command_run():
            attach(ROOT, (), tmp_path)
            process_log.data(RESULTS, "/r")
            process_log.coded("run_superseded: x moved")
            process_log.crypto_log(CRYPTO_INFO, None, "after")
    finally:
        sys.stdout = real
    text, _ = files(tmp_path)
    assert text == ["[info] results:   /r", "[notice] run_superseded: x moved", "[info] after"]
