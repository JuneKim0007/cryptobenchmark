"""The parse-only check of a global.yaml and its test set before any build: the real parsers, through CheckConfigKt; a composition's resolved
document and its layer sources come from the same output."""
import functools
import pathlib
import shlex

from cryptobench.shared.device import gradle_runner
from cryptobench.shared.document.document import parse_yaml
from cryptobench.shared.errors.coded import Coded


class ConfigCheckError(Coded):
    pass


def parse_all(files):
    """One {global, testSet, bundled, resolved, sources} per file; the first refusal is one ConfigCheckError line."""
    try:
        output = gradle_runner.output_of(shlex.join(map(str, files)), "CheckConfigKt")
    except gradle_runner.ToolFailed as e:
        raise ConfigCheckError(str(e)) from None
    return parse_yaml("\n".join(output), "CheckConfigKt output", shape=list)


def parsed(global_file):
    return _parsed(pathlib.Path(global_file).expanduser().resolve())


# cached by the resolved path: CheckConfigKt starts Gradle, so a process asks it once per file
@functools.cache
def _parsed(global_file):
    return parse_all([global_file])[0]
