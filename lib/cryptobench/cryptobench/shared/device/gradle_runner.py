"""Runs one command of the benchmark's CLI build and turns its failure into the few lines a person needs; its coded lines join the log once it exits."""
import re

from cryptobench.shared.device import timeouts

from cryptobench.shared.errors.line import one_line
from cryptobench.shared.errors.failures import CommandError
from cryptobench.shared import paths
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.log.levels import CRYPTO_ERROR
from cryptobench.shared.log.stdout import level_in
from cryptobench.shared.log.tty import dump, relay

WRAPPER = paths.repo().gradlew
CLI = paths.repo().benchmark_cli
# the wrapper prints these on stdout the first time it unpacks a distribution, before the tool runs
BOOTSTRAP = ("Downloading https://services.gradle.org/", "Set executable permissions for:", "Unzipping ", "Welcome to Gradle")
NOISE = ("> Task ", "FAILURE:", "BUILD FAILED", "* Try:", "* Get more help", "* What went wrong", "> Process 'command", "Run with --", "* Exception is:")


def failure_message(output):
    """The tool's error lines (an error: label, or a code codes.yaml calls an error) and what follows them, else the last few lines that are not
    gradle's boilerplate; a warning or a skip is never the failure."""
    reported, following = [], False
    for line in output:
        level, text = level_in(line)
        if level == CRYPTO_ERROR:
            reported.append(text)
            following = True
        elif following and line.startswith("  "):
            reported.append(line)
        else:
            following = False
    fallback = [line for line in output if line.strip() and not line.startswith(NOISE)]
    return "\n".join(reported or fallback[-5:])[:2000]


def build(root, tasks, step, env, stream=False):
    """A build of root's own tasks (an install, a compile), not a CLI main: the finished process; streamed, both pipes are relayed."""
    command = [str(root / "gradlew"), "-p", str(root), *tasks]
    return timeouts.streamed(step, command, relay, relay, env=env) if stream else timeouts.run(step, command, capture_output=True, text=True, env=env)


class ToolFailed(Exception):
    pass


def _command(arguments, main_class, properties=()):
    command = [str(WRAPPER), "-p", str(CLI), "run", "--no-daemon", "-q", f"-PmainClass={main_class}", *properties]
    # Gradle refuses an empty --args
    if arguments:
        command.append(f"--args={arguments}")
    return command


def tool_lines(stdout):
    """The tool's own stdout lines: the wrapper's bootstrap lines and its download progress dots dropped."""
    return [l for l in stdout.strip().splitlines() if not l.startswith(BOOTSTRAP) and not re.fullmatch(r"[.\d%]+", l.strip())]


def output_of(arguments, main_class):
    """The tool's stdout lines; its failure is one ToolFailed line, for a caller that goes on or words it itself."""
    result = timeouts.run("gradle", _command(arguments, main_class), capture_output=True, text=True)
    if result.returncode != 0:
        raise ToolFailed(one_line(failure_message((result.stdout + result.stderr).splitlines())))
    return tool_lines(result.stdout)


def _stop(message):
    raise CommandError(message)


def run(arguments, stacktrace, stream=False, *, main_class, properties=(), failed=_stop):
    """properties are -P build properties;
    failed takes the failure's lines instead of stopping the run, for a caller that keeps what the tool wrote before it died."""
    if not WRAPPER.is_file():
        raise CommandError(f"missing_file: {WRAPPER}")
    command = _command(arguments, main_class, properties)
    # streamed, stderr reaches the terminal while the tool runs and nothing is logged until it exits
    result = timeouts.streamed("gradle", command, err=relay) if stream else timeouts.run("gradle", command, capture_output=True, text=True)
    output = (result.stdout + result.stderr).splitlines()
    pass_on(result.stderr.splitlines())
    if result.returncode != 0:
        if stacktrace and not stream:
            dump("\n".join(output))
        failed(failure_message(output))
        return []
    return tool_lines(result.stdout)


def pass_on(lines):
    """The tool's stderr lines with a level label or a known code, into the log; its error lines are the failure, worded by the caller."""
    process_log.adopt("\n".join(line for line in lines if not line.startswith(" ") and level_in(line)[0] not in (None, CRYPTO_ERROR)))
