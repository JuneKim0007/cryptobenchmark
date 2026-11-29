"""The energy scripts print without cryptobench: a progress label is padded as stdout.label pads it, a coded line starts with a known code."""
import ast
import pathlib
import re

from cryptobench.shared.errors.glossary import codes
from cryptobench.shared.log.stdout import WIDTH

SCRIPTS = sorted(pathlib.Path(__file__).resolve().parents[1].glob("*.py"))
LABELLED = re.compile(r"^([a-z_-]+):( +)")


def printed():
    for path in SCRIPTS:
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "print" and node.args and isinstance(node.args[0], ast.JoinedStr):
                first = node.args[0].values[0]
                if isinstance(first, ast.Constant) and (found := LABELLED.match(first.value)):
                    yield f"{path.name}:{node.lineno}", found.group(1), len(found.group(0))


def test_each_label_is_padded_to_the_runner_s_width_or_is_a_code():
    assert [(site, word) for site, word, width in printed() if word not in codes() and width != WIDTH] == []
    assert {word for _, word, _ in printed() if word in codes()} >= {"energy_case_invalid", "energy_case_flagged", "rails_buffer_full"}
