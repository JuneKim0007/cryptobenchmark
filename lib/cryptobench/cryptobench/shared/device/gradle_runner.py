"""Runs one command of the benchmark's CLI build and turns its failure into the few lines a person needs."""
import re
import subprocess
import sys

from cryptobench.shared.device import timeouts

from cryptobench.shared.errors.line import one_line
from cryptobench.shared.errors.failures import CommandError
from cryptobench.shared import paths
from cryptobench.shared.log.crypto_log import coded_parts, process_log
from cryptobench.shared.log.levels import CRYPTO_ERROR, CRYPTO_INFO, known_level
from cryptobench.shared.log.stdout import level_in

WRAPPER = paths.repo().gradlew
CLI = paths.repo().benchmark_cli
PASSED_ON = ("warning:", "skipped:", "reused:", "allocation_runs_changed:", "not_in_plan:", "no_metrics:",
             "not_converted:", "not_merged:", "energy_not_joined:")
# the wrapper prints these on stdout the first time it unpacks a distribution, before the tool runs
BOOTSTRAP = ("Downloading https://services.gradle.org/", "Set executable permissions for:", "Unzipping ", "Welcome to Gradle")
NOISE = ("FAILURE:", "BUILD FAILED", "* Try:", "* Get more help", "* What went wrong", "> Process 'command", "Run with --", "* Exception is:")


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
    if stream:
        result = timeouts.run("gradle", command, stdout=subprocess.PIPE, text=True)
        if result.returncode != 0:
            failed(f"{main_class} failed; rerun without --stream for a filtered message")
            return []
        return tool_lines(result.stdout)
    result = timeouts.run("gradle", command, capture_output=True, text=True)
    output = (result.stdout + result.stderr).splitlines()
    if result.returncode != 0:
        if stacktrace:
            print("\n".join(output), file=sys.stderr)
        pass_on(output)
        failed(failure_message(output))
        return []
    pass_on(output)
    return tool_lines(result.stdout)


def pass_on(output):
    """Each passed-on line at its own level; a word codes.yaml does not know (skipped:, reused:) is plain text at INFO."""
    for line in output:
        if line.startswith(PASSED_ON):
            level, text = level_in(line)
            code, detail = coded_parts(text)
            process_log.crypto_log(CRYPTO_INFO if level is None else level, *((code, detail) if known_level(code) else (None, text)))
