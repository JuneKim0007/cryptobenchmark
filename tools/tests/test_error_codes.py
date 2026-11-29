"""The glossary (codes.yaml) both ways: every code Python raises or reports and every code a Kotlin main source writes is
in it; every code in it is written somewhere as a literal, or is a stored outcome."""
import ast
import pathlib
import re
import subprocess

from cryptobench.shared.errors.glossary import CLASSES, codes

REPO = pathlib.Path(__file__).resolve().parents[2]
PYTHON = ("apps/benchmark-runner", "apps/perf-repair/src", "apps/cli", "lib/cryptobench")
KOTLIN = "apps/benchmark"
HOLE = "\ue000"
# a text's leading word, `{...}` as a hole, before a colon, a semicolon or the end; a code when underscored, or one word
LEADING = re.compile(rf"^([a-z{HOLE}][a-z0-9_{HOLE}]*)([:;]|$)")
REPORTERS = {"fail", "coded", "terminate", "halt", "halt_of", "warning", "exit"}
PREFIX = re.compile(r"^(?:warning|error|skipped|facade(?: [a-z]+)?): ")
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


def test_every_raised_or_written_code_is_in_the_glossary():
    # a one-word code is left out: `families: ...` is prose as often as `invalid: ...` is a code
    raised = python()[0]
    for code, sites in kotlin().items():
        raised.setdefault(code, []).extend(sites)
    assert {p: sites for p, sites in raised.items() if "_" in p and not known(p)} == {}


def guide_step(code, entry):
    """`<step>_failed`, written only through a hole; perf-repair tests/test_stop.py pins these to the guide's steps."""
    return code.endswith("_failed") and entry.get("stops", {}).get("next") == codes()["app_failed"]["stops"]["next"]


def test_every_glossary_code_is_written_somewhere_or_is_a_stored_outcome():
    # a hole pattern would cover every entry it matches, so only a literal counts
    written = {p for p in python()[1] | set(kotlin()) if "[" not in p}
    unused = [c for c, e in codes().items() if e["kind"] != "outcome" and c not in written and not guide_step(c, e)]
    assert unused == []


def test_a_code_s_exit_is_its_class_and_no_stops_entry_holds_one():
    assert [c for c, e in codes().items() if e.get("class", "failed") not in CLASSES] == []
    assert [c for c, e in codes().items() if "exit" in e.get("stops", {})] == []


def calls(name):
    """(path:line, first argument's literal text) of each call to name in the Python sources; None for an argument built at run time."""
    for root in PYTHON:
        for path in tracked(root, "*.py"):
            if "tests" in path.relative_to(REPO).parts or path.name.startswith("test_") or not path.is_file():
                continue
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) == name and node.args:
                    yield f"{path.relative_to(REPO)}:{node.lineno}", literal(node.args[0])


def test_a_go_on_line_starts_with_its_code():
    # a line whose code is run-time data starts with a hole
    assert [site for site, text in calls("coded") if text and not text.startswith(HOLE) and not (leading(text) and known(leading(text)))] == []


# the bootstrap line before any import; the energy scripts run in their own venv without cryptobench
HAND_LABELLED_OK = ("apps/benchmark-runner/failure.py", "apps/benchmark-runner/energy/")


def test_a_script_that_can_log_never_prints_a_level_label_by_hand():
    labelled = re.compile(r"^(warning|error|notice|note): ")
    found = [site for site, text in calls("print") if text and labelled.match(text) and not site.startswith(HAND_LABELLED_OK)]
    assert found == []


def test_no_log_call_writes_a_line_resume_reads_as_given_up():
    # rules.GAVE_UP: only measure.py's failure path, whose text is run-time data, may log case_failed or case_skipped
    gave_up = ("case_failed", "case_skipped")
    written = [site for name in ("coded", "INFO_LINE", "DEBUG_LINE") for site, text in calls(name) if text and text.startswith(gave_up)]
    coded = [site for root in PYTHON for path in tracked(root, "*.py") if "tests" not in path.relative_to(REPO).parts and path.is_file()
             for node in ast.walk(ast.parse(path.read_text())) if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "crypto_log"
             and len(node.args) > 1 and literal(node.args[1]) in gave_up for site in [f"{path.relative_to(REPO)}:{node.lineno}"]]
    assert written + coded == []
