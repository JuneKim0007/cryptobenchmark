"""Logging state a command sets for its process (handlers, levels, the tty, the event sink), saved before a test and put back after it;
bound_step: a command's body with its folder bound when the run says; run_logged: one command run and what each of its sinks kept."""
import argparse
import io
import json
import logging
from contextlib import contextmanager, nullcontext, redirect_stderr, redirect_stdout
from dataclasses import dataclass
from pathlib import Path

import pytest

from cryptobench.shared.log import attach as log_attach
from cryptobench.shared.log import sink as sink_module
from cryptobench.shared.log.emit import LOGGER
from cryptobench.shared.log.flags import add_log_flags, apply_log_flags
from cryptobench.shared.log.problems import kept_in
from cryptobench.shared.log.tty import TTY
from cryptobench.shared.paths import UNIT_CRYPTO_LOG, RunTree


@contextmanager
def isolate(monkeypatch):
    """Yields named(*names, clear=False): each named logger and the event logger kept as they are now; clear drops their handlers but the
    tty's. The first named logger is returned. On exit the sink is closed and every kept logger and the tty level restored."""
    kept, tty = {}, TTY.level
    monkeypatch.delenv(log_attach.RUN_ENV, raising=False)

    def named(*names, clear=False):
        loggers = [logging.getLogger(name) for name in names]
        for logger in (*loggers, LOGGER):
            kept.setdefault(logger, (list(logger.handlers), logger.level))
        for logger in loggers if clear else ():
            logger.handlers[:] = [h for h in logger.handlers if h is TTY]
        return loggers[0] if loggers else LOGGER
    try:
        yield named
    finally:
        log_attach.SINK.close()
        for logger, (handlers, level) in kept.items():
            logger.handlers[:] = handlers
            logger.setLevel(level)
        TTY.level = tty


class Closed:
    """A stdout whose reader went away."""
    def write(self, _text):
        raise BrokenPipeError(32, "Broken pipe")

    def flush(self):
        raise BrokenPipeError(32, "Broken pipe")


@dataclass
class Logged:
    """What one logged run left: the terminal's two streams, crypto.log without timestamps, events.jsonl, the problems, what it raised."""
    out: str
    err: str
    folder: Path
    problems: list | None
    raised: BaseException | None

    @property
    def text(self):
        path = self.folder / UNIT_CRYPTO_LOG
        return [line.split(" ", 1)[1] for line in path.read_text().splitlines()] if path.is_file() else []

    @property
    def events(self):
        path = RunTree(self.folder).log.events
        return [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []


def bound_step(script, bind, bound):
    """script(bind) as a command's body: the folder bound before it when bound is "first", by script(bind) ("by-script") or never; its
    return."""
    def step():
        if bound == "first":
            bind()
        return script(bind)
    return step


def run_logged(folder, script, *, root=log_attach.LIBRARY_ROOT, argv=None, bound="first", unwritable=False, buffer_limit=None,
               stdout=None, problems=True, outcome="ok", env=None, views=(), before=None):
    """One command run under root: argv's log flags applied (None: none), script(bind) bound as bound_step; knobs: an unwritable folder,
    a smaller sink buffer, a closed stdout, the env during the run, the sink's views, before(): records logged once attached and before the
    run opens; outcome: the run's when script returns."""
    out, err, found, raised = io.StringIO(), io.StringIO(), [] if problems else None, None
    with pytest.MonkeyPatch.context() as patch, redirect_stdout(Closed() if stdout == "closed" else out), redirect_stderr(err):
        if stdout == "closed":
            patch.setattr(logging, "raiseExceptions", False)
        for name, value in (env or {}).items():
            patch.setenv(name, value)
        if buffer_limit is not None:
            patch.setattr(sink_module, "BUFFER_LIMIT", buffer_limit)
        if argv is not None:
            parser = argparse.ArgumentParser()
            add_log_flags(parser)
            apply_log_flags(parser.parse_args(argv))
        step = bound_step(script, lambda: log_attach.attach(root, views, folder), bound)
        log_attach.attach(root, views)
        if before is not None:
            before()
        if unwritable:
            folder.chmod(0o500)
        try:
            with log_attach.command_run() as run, (kept_in(found) if problems else nullcontext()):
                step()
                run.outcome = outcome
        except BaseException as error:
            raised = error
        finally:
            if unwritable:
                folder.chmod(0o700)
    return Logged(out.getvalue(), err.getvalue(), folder, found, raised)
