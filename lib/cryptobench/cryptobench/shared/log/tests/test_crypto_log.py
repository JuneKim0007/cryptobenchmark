"""crypto_log: the level each code takes, the tty threshold per flag and from the parent, crypto.log's line, context, a log that cannot be written."""
import argparse
import logging
import os
import re
import subprocess
import sys

import pytest

from cryptobench.shared.errors.glossary import codes
from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.log import attach as log_attach
from cryptobench.shared.log.attach import attach, command_run
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.log.emit import LOGGER
from cryptobench.shared.log.flags import LEVEL_ENV, add_log_flags, apply_log_flags
from cryptobench.shared.log.levels import CRYPTO_DEBUG, CRYPTO_ERROR, CRYPTO_INFO, CRYPTO_NOTICE, CRYPTO_WARN, KIND_LEVELS, level_of
from cryptobench.shared.log.tty import TTY, set_tty_level
from cryptobench.shared.paths import UNIT_CRYPTO_LOG
from cryptobench.shared.log.problems import kept_in

ROOT = log_attach.LIBRARY_ROOT
LINE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z \[(debug|info|notice|warn|error)\] .+")
RUN = re.compile(r".+ \[info\] run \S+ (started|ended): .+")


@pytest.fixture(autouse=True)
def restored(monkeypatch):
    monkeypatch.delenv(LEVEL_ENV, raising=False)
    levels = (TTY.level, LOGGER.level, logging.getLogger(ROOT).level)
    handlers = (list(LOGGER.handlers), list(logging.getLogger(ROOT).handlers))
    yield
    log_attach.SINK.close()
    TTY.level, LOGGER.level, logging.getLogger(ROOT).level = levels
    LOGGER.handlers[:], logging.getLogger(ROOT).handlers[:] = handlers


def flags(*argv):
    parser = argparse.ArgumentParser()
    add_log_flags(parser)
    return parser.parse_args(argv)


def every_level():
    for level in (CRYPTO_DEBUG, CRYPTO_INFO, CRYPTO_NOTICE, CRYPTO_WARN, CRYPTO_ERROR):
        process_log.crypto_log(level, None, f"at {level}")


def test_every_code_in_codes_yaml_resolves_to_a_level():
    assert {code: level_of(code) for code in codes()} == {code: KIND_LEVELS[entry["kind"]] for code, entry in codes().items()}


def test_a_coded_line_without_a_level_takes_its_kind(capsys):
    process_log.crypto_log(None, "refused_plan", "metrics [ALLOCATION]")
    process_log.crypto_log(None, "bundled_android_only", "x")
    process_log.crypto_log(None, "check_ok", "3 nodes")
    assert capsys.readouterr() == ("notice: bundled_android_only: x\ncheck_ok: 3 nodes\n", "error: refused_plan: metrics [ALLOCATION]\n")
    with pytest.raises(KeyError):
        process_log.crypto_log(None, "not_a_known_code", "x")


@pytest.mark.parametrize("argv, shown", [
    ((), ["at 20", "notice: at 25", "warning: at 30", "error: at 40"]),
    (("--log-level", "debug"), ["debug: at 10", "at 20", "notice: at 25", "warning: at 30", "error: at 40"]),
    (("--log-level", "notice"), ["notice: at 25", "warning: at 30", "error: at 40"]),
    (("--log-level", "warn"), ["warning: at 30", "error: at 40"]),
    (("--log-level", "error"), ["error: at 40"]),
    (("-q",), ["error: at 40"]),
])
def test_the_tty_shows_its_threshold_and_above(argv, shown, capsys):
    apply_log_flags(flags(*argv))
    every_level()
    out, err = capsys.readouterr()
    assert out.splitlines() + err.splitlines() == shown
    assert err.splitlines() == ["error: at 40"]


def test_a_child_takes_the_parents_level_and_a_flag_outranks_it(monkeypatch):
    apply_log_flags(flags("--log-level", "warn"))
    child = subprocess.run([sys.executable, "-c", "import argparse; from cryptobench.shared.log.flags import add_log_flags, apply_log_flags; "
                            "p = argparse.ArgumentParser(); add_log_flags(p); print(apply_log_flags(p.parse_args([])))"],
                           capture_output=True, text=True, env=os.environ, check=True)
    assert int(child.stdout) == CRYPTO_WARN
    assert apply_log_flags(flags("--log-level", "debug")) == CRYPTO_DEBUG and os.environ[LEVEL_ENV] == "debug"


def test_without_the_variable_the_level_is_info_and_an_invalid_one_is_refused(monkeypatch):
    assert apply_log_flags(flags()) == CRYPTO_INFO
    monkeypatch.setenv(LEVEL_ENV, "loud")
    with pytest.raises(InputError, match=f"^log_level_invalid: {LEVEL_ENV}: 'loud' is not one of debug, info, notice, warn, error$"):
        apply_log_flags(flags())


def test_a_bound_problems_list_gets_each_very_important_line_whatever_the_threshold(capsys):
    set_tty_level(CRYPTO_ERROR)
    with kept_in([]) as problems:
        process_log.coded("energy_failed: adb lost")
        process_log.coded("plan_not_pulled: adb lost")
    process_log.coded("energy_failed: after the block")
    assert problems == ["energy_failed: adb lost"] and capsys.readouterr() == ("", "")


def test_run_log_holds_every_level_one_flushed_line_each_with_the_context(tmp_path, capsys):
    set_tty_level(CRYPTO_ERROR)
    attach(ROOT, ())
    with command_run():
        process_log.crypto_log(CRYPTO_DEBUG, None, "before the folder")
        attach(ROOT, (), tmp_path)
        target = process_log.derive(target="pixel").derive(suite="tiny")
        target.crypto_log(CRYPTO_WARN, "plan_not_pulled", "adb lost")
        assert (tmp_path / UNIT_CRYPTO_LOG).read_text().splitlines()[-1].endswith("[warn] plan_not_pulled: pixel tiny: adb lost")
        logging.getLogger(f"{ROOT}.x").info("a plain record")
    lines = (tmp_path / UNIT_CRYPTO_LOG).read_text().splitlines()
    assert all(LINE.fullmatch(line) for line in lines)
    assert RUN.fullmatch(lines[0]) and RUN.fullmatch(lines[-1]) and lines[0].split()[3] == lines[-1].split()[3]
    assert [line.split(" ", 1)[1] for line in lines[1:-1]] == ["[debug] before the folder", "[warn] plan_not_pulled: pixel tiny: adb lost",
                                                         "[info] a plain record"]
    assert capsys.readouterr() == ("", "")


def test_the_tty_puts_the_subject_first(capsys):
    process_log.derive(target="pixel", suite="tiny").crypto_log(CRYPTO_WARN, "plan_not_pulled", "adb lost")
    assert capsys.readouterr().out == "warning: pixel tiny: plan_not_pulled: adb lost\n"
    with pytest.raises(ValueError):
        process_log.derive(device="x")


def test_a_folder_the_log_cannot_write_is_one_coded_line_and_the_run_goes_on(tmp_path, capsys):
    attach(ROOT, ())
    with command_run():
        process_log.crypto_log(CRYPTO_INFO, None, "buffered")
        tmp_path.chmod(0o500)
        try:
            attach(ROOT, (), tmp_path)
            process_log.crypto_log(CRYPTO_WARN, "plan_not_pulled", "adb lost")
            process_log.crypto_log(CRYPTO_INFO, None, "after")
        finally:
            tmp_path.chmod(0o700)
    out, err = capsys.readouterr()
    assert out == "buffered\nwarning: plan_not_pulled: adb lost\nafter\n"
    assert err.splitlines() == [f"error: log_unwritable: {tmp_path}/log/events.jsonl: Permission denied; the run goes on without its log files"]
    assert not (tmp_path / "log").exists()


@pytest.mark.parametrize("root", [log_attach.LIBRARY_ROOT, "perfrepair"])
def test_every_level_reaches_the_files_under_each_production_root(root, tmp_path, capsys):
    attach(root, ())
    try:
        with command_run():
            attach(root, (), tmp_path)
            process_log.crypto_log(CRYPTO_DEBUG, None, "a debug line")
            process_log.derive(target="t").crypto_log(CRYPTO_DEBUG, None, "with context")
            process_log.crypto_log(CRYPTO_INFO, None, "an info line")
    finally:
        logging.getLogger(root).handlers[:] = [h for h in logging.getLogger(root).handlers if h is not TTY and h is not log_attach.SINK]
    lines = [line.split(" ", 1)[1] for line in (tmp_path / UNIT_CRYPTO_LOG).read_text().splitlines()]
    assert [line for line in lines if not line.startswith("[info] run ")] == ["[debug] a debug line", "[debug] t: with context", "[info] an info line"]
    assert capsys.readouterr().out == "an info line\n"


def test_the_flags_work_before_and_after_a_subcommand(capsys):
    from cryptobench.shared.log.flags import LogParser
    parser = LogParser()
    parser.add_subparsers(dest="command").add_parser("summary")
    assert parser.parse_args(["-q", "summary"]).quiet and TTY.level == CRYPTO_ERROR
    assert parser.parse_args(["summary", "--log-level", "debug"]).log_level == "debug" and TTY.level == CRYPTO_DEBUG
    assert not parser.parse_args(["summary"]).quiet
    assert parser.parse_args(["-q", "summary", "--log-level", "debug"]).log_level == "debug" and TTY.level == CRYPTO_DEBUG
    assert parser.parse_args(["--log-level", "debug", "summary", "-q"]).quiet and TTY.level == CRYPTO_ERROR


def test_a_captured_child_logs_every_level_and_its_parent_relays_at_its_own(capsys):
    from cryptobench.shared.log.flags import captured
    from cryptobench.shared.log.tty import relay
    child = subprocess.run([sys.executable, "-c", "from cryptobench.shared.log.flags import LogParser; from cryptobench.shared.log.crypto_log "
                            "import process_log; LogParser().parse_args([]); [process_log.crypto_log(l, None, f'at {l}') for l in (10, 20, 30)]"],
                           capture_output=True, text=True, env=captured({**os.environ, LEVEL_ENV: "error"}), check=True)
    assert child.stdout.splitlines() == ["debug: at 10", "at 20", "warning: at 30"]
    set_tty_level(CRYPTO_INFO)
    for line in child.stdout.splitlines() + ["error: x: y"]:
        relay(line)
    assert capsys.readouterr() == ("at 20\nwarning: at 30\n", "error: x: y\n")


def test_a_plain_record_under_the_library_root_reaches_the_tty_once(capsys):
    attach(ROOT, ())
    try:
        logging.getLogger(f"{ROOT}.somewhere").warning("plain")
        process_log.crypto_log(CRYPTO_INFO, None, "a line")
    finally:
        log_attach.SINK.close()
    assert capsys.readouterr().out == "warning: plain\na line\n"


def test_an_unwritable_folder_bound_after_dropped_records_is_one_line_and_the_run_goes_on(tmp_path, monkeypatch, capsys):
    from cryptobench.shared.log import sink as sink_module
    monkeypatch.setattr(sink_module, "BUFFER_LIMIT", 2)
    attach(ROOT, ())
    with command_run():
        for n in range(5):
            process_log.crypto_log(CRYPTO_DEBUG, None, f"before {n}")
        tmp_path.chmod(0o500)
        try:
            attach(ROOT, (), tmp_path)
            process_log.crypto_log(CRYPTO_INFO, None, "after")
        finally:
            tmp_path.chmod(0o700)
    out, err = capsys.readouterr()
    assert out == "after\n" and len(err.splitlines()) == 1 and err.startswith("error: log_unwritable: ")
