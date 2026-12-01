"""Source rules over the glossary (codes.yaml): every code Python raises or reports and every code a Kotlin main source writes is in it;
every code in it is written somewhere as a literal, or is a stored outcome; a go-on line starts with its code; labels are the tty's."""
import ast
import pathlib
import re
import subprocess

import pytest

from cryptobench.shared.errors.glossary import codes
from cryptobench.shared.log import stdout

REPO = pathlib.Path(__file__).resolve().parents[2]
PYTHON = ("apps/benchmark-runner", "apps/perf-repair/src", "apps/cli", "lib/cryptobench")
KOTLIN = "apps/benchmark"
HOLE = "\ue000"
# a text's leading word, `{...}` as a hole, before a colon, a semicolon or the end; a code when underscored, or one word
LEADING = re.compile(rf"^([a-z{HOLE}][a-z0-9_{HOLE}]*)([:;]|$)")
REPORTERS = {"fail", "coded", "terminate", "halt", "halt_of", "warning", "exit"}
PREFIX = re.compile(r"^(?:warning|error|notice|skipped|facade(?: [a-z]+)?): ")
KOTLIN_LITERAL = re.compile(r'"((?:[^"\\$]|\\.|\$\{[^}]*\}|\$)*)"')
KOTLIN_TEMPLATE = re.compile(r"\$\{[^}]*\}|\$[A-Za-z_]\w*")


def tracked(root, pattern):
    """The files git lists under root, untracked ones included, so a new file counts before its commit."""
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", pattern],
                         cwd=REPO / root, capture_output=True, text=True, check=True).stdout
    return sorted(REPO / root / name for name in out.split("\0") if name)


def leading(text):
    """The code a text starts with as a pattern, a hole matching any word; None for prose."""
    found = LEADING.match(text)
    if not found:
        return None
    word, after = found.groups()
    if "_" in word.replace(HOLE, "") and not word.startswith("_") and not word.endswith("_"):
        return re.sub(f"{HOLE}+", "[a-z0-9_]+", word)
    return word if HOLE not in word and "_" not in word and after in (":", "") else None


def unprefixed(text):
    return PREFIX.sub("", text, count=1)


def literal(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else HOLE for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return literal(node.left)
    return None


def python():
    """(raised, written): codes a raise or reporter call starts its message with, and every string that starts with a code."""
    raised, written = {}, set()
    for root in PYTHON:
        for path in tracked(root, "*.py"):
            if "tests" in path.relative_to(REPO).parts or path.name.startswith("test_") or not path.is_file():
                continue
            for node in ast.walk(ast.parse(path.read_text())):
                if (text := literal(node)) is not None and (code := leading(unprefixed(text))):
                    written.add(code)
                call = node.exc if isinstance(node, ast.Raise) else node
                # crypto_log(level, code, detail): the code is its own argument
                if isinstance(call, ast.Call) and getattr(call.func, "attr", "") == "crypto_log" and len(call.args) > 1 \
                        and isinstance(code := literal(call.args[1]), str):
                    written.add(code)
                    raised.setdefault(code, []).append(f"{path.relative_to(REPO)}:{node.lineno}")
                if not isinstance(call, ast.Call) or not call.args or (text := literal(call.args[0])) is None:
                    continue
                name = getattr(call.func, "id", getattr(call.func, "attr", ""))
                if name == "print" and PREFIX.match(text):
                    text = unprefixed(text)
                elif not (isinstance(node, ast.Raise) or name in REPORTERS):
                    continue
                if code := leading(text):
                    raised.setdefault(code, []).append(f"{path.relative_to(REPO)}:{node.lineno}")
    return raised, written


def kotlin():
    """Every main-source string literal that starts with a code, after a warning:, error:, skipped: or facade prefix."""
    found = {}
    for path in tracked(KOTLIN, "*.kt"):
        if "/src/main/" not in path.as_posix():
            continue
        for n, line in enumerate(path.read_text().splitlines(), 1):
            for m in KOTLIN_LITERAL.finditer(line):
                text = KOTLIN_TEMPLATE.sub(HOLE, m.group(1))
                if (code := leading(unprefixed(text))):
                    found.setdefault(code, []).append(f"{path.relative_to(REPO)}:{n}")
    return found


def known(pattern):
    return any(re.fullmatch(pattern, code) for code in codes())


def unknown_raised():
    # a one-word code is left out: `families: ...` is prose as often as `invalid: ...` is a code
    raised = python()[0]
    for code, sites in kotlin().items():
        raised.setdefault(code, []).extend(sites)
    return {p: sites for p, sites in raised.items() if "_" in p and not known(p)}


def guide_step(code, entry):
    """`<step>_failed`, written only through a hole; perf-repair tests/test_stop.py pins these to the guide's steps."""
    return code.endswith("_failed") and entry.get("stops", {}).get("next") == codes()["app_failed"]["stops"]["next"]


def unwritten():
    # a hole pattern would cover every entry it matches, so only a literal counts
    written = {p for p in python()[1] | set(kotlin()) if "[" not in p}
    return [c for c, e in codes().items() if e["kind"] != "outcome" and c not in written and not guide_step(c, e)]


def calls(name):
    """(path:line, first argument's literal text) of each call to name in the Python sources; None for an argument built at run time."""
    for root in PYTHON:
        for path in tracked(root, "*.py"):
            if "tests" in path.relative_to(REPO).parts or path.name.startswith("test_") or not path.is_file():
                continue
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) == name and node.args:
                    yield f"{path.relative_to(REPO)}:{node.lineno}", literal(node.args[0])


def uncoded_go_on():
    # a line whose code is run-time data starts with a hole
    return [site for site, text in calls("coded") if text and not text.startswith(HOLE) and not (leading(text) and known(leading(text)))]


# the bootstrap line before any import; the energy scripts run in their own venv without cryptobench
HAND_LABELLED_OK = ("apps/benchmark-runner/failure.py", "apps/benchmark-runner/energy/")


def hand_labelled():
    labelled = re.compile(r"^(warning|error|notice|note): ")
    return [site for site, text in calls("print") if text and labelled.match(text) and not site.startswith(HAND_LABELLED_OK)]


def kotlin_labels_not_the_tty_s():
    """The level labels the Kotlin mains print are exactly the terminal's warning, error and notice labels."""
    labels = {f"{m.group(1)}: " for path in tracked(KOTLIN, "*.kt") if "/src/main/" in path.as_posix()
              for m in re.finditer(r'"(warning|error|notice|debug|warn|note): ', path.read_text())}
    return sorted(labels ^ {stdout.WARNING, stdout.ERROR, stdout.NOTICE})


@pytest.mark.process
@pytest.mark.parametrize("rule", [unknown_raised, unwritten, uncoded_go_on, hand_labelled, kotlin_labels_not_the_tty_s],
                         ids=["raised-in-glossary", "glossary-written", "go-on-starts-with-code", "no-hand-label", "kotlin-labels-are-tty-s"])
def test_source_rule(rule):
    assert not rule()
