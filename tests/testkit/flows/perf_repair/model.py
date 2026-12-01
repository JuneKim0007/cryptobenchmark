"""The model's side of a flow: the packaged prompts, scripted answers, and what log/ai and the events say was asked."""
import re
from pathlib import Path

import yaml

from cryptobench.shared.paths import RunTree
from perfrepair.ai.log.attempt_log import read_log
from perfrepair.ai.runtime.prompt import PromptLibrary

LIBRARY = PromptLibrary.load()


def library_with(texts):
    """The packaged prompts with the named ones replaced by text."""
    unknown = sorted(set(texts) - set(LIBRARY.entries))
    assert not unknown, f"prompt_unknown: {unknown}"
    return PromptLibrary(LIBRARY.entries, {**LIBRARY.texts, **texts},
                         {**LIBRARY.sources, **{name: Path(f"<{name}>") for name in texts}})


def label_charter(schema):
    return library_with({"parse/algorithm-classify": "SYS"}).charter("parse/algorithm-classify", schema)


FIRST_CANDIDATE = re.compile(r"^  (C\d+) = ", re.M)
FIRST_OPTION = re.compile(r"^  (R\d+) = ", re.M)


def first_candidate(task, *_):
    """A Select model that takes code's first candidate, or none when code has none."""
    if task.name == "review":
        return {"tool": "verdict", "args": {"verdict": "accept", "reason": "agrees"}}
    found = FIRST_CANDIDATE.search(task.text) or ("CANDIDATES (best" in task.text and FIRST_OPTION.search(task.text))
    return {"tool": "submit", "args": {"option": found.group(1) if found else "none", "reason": "faster"}}


def same_name(task, *_):
    """A grouping model that joins an item to the group holding its name, else opens g-<id>."""
    message = yaml.safe_load(task.text)
    item = message["item"]
    for group in message["groups"]:
        if any(m.startswith(f"{item['name']} @") for m in group["members"]):
            return {"group": group["id"], "newGroup": {"id": "", "description": ""}, "amend": [], "reason": "same"}
    return {"group": "", "newGroup": {"id": f"g-{item['id']}", "description": f"the function {item['name']}"}, "amend": [], "reason": "new"}


def logged(device, job):
    """log/ai/<job>.yaml's attempts; none when the job never ran."""
    path = RunTree(device).log.ai(job)
    return read_log(path)["attempts"] if path.is_file() else []


def model_calls(device, job, app=None):
    return sum(len(a["turns"]) for a in logged(device, job) if app is None or a.get("app") == app)


def guide_ends(events):
    """Each guide step the events end: (step, outcome, code), the code a stop's."""
    return [(e.step, e.outcome, e.data.get("code") or (e.detail or "").split(":")[0] if e.outcome == "stop" else None)
            for e in events if e.stage == "guide" and e.event == "end"]
