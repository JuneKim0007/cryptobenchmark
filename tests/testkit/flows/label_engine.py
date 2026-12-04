"""The engine's own flows on the scripted transport: a decision kind of items a, b, c the model labels, and a job that picks a colour."""
import json
from dataclasses import dataclass, field

from perfrepair.ai.job import Job
from perfrepair.ai.model.tier import Ladder, Tier
from perfrepair.ai.runtime.engine.ask import Limits
from perfrepair.ai.runtime.engine.replay import project
from perfrepair.ai.runtime.gateway.spawn import Spawned
from perfrepair.ai.tools.tool import args_schema
from perfrepair.dto.prompt import TaskPrompt
from testkit.fakes.transport import transport


@dataclass(frozen=True)
class Thing:
    key: str


@dataclass
class Labels:
    seen: dict = field(default_factory=dict)
    version: int = 0


class LabelKind:
    """Items a, b, c labelled by the model; its state.json saved beside the outbox."""
    name = "labels"

    def __init__(self, root=None, keys="abc"):
        self.root, self._items = root, [Thing(k) for k in keys]

    def items(self):
        return self._items

    def pending(self):
        return self._items

    def empty(self):
        return Labels()

    def admit(self, item):
        return []

    def label(self, item):
        return item.key

    def render(self, item, state):
        return TaskPrompt(self.name, f"ITEM {item.key}", item.key)

    def check(self, item, text, state):
        label = json.loads(text).get("label", "")
        return ({"label": label}, []) if label else (None, ["label is empty"])

    def apply(self, state, item, record):
        state.seen[item.key] = record.decision["label"] if record.decision else None
        state.version += 1

    def validate(self, state, records):
        return [] if project(self, records) == state else ["state differs from the replay"]

    def documents(self, state, records):
        return {self.root / "state.json": state.seen} if self.root else {}


def label_of(task):
    return task.text.split()[1]


def labelled(task, *_):
    return {"label": label_of(task)}


def billed():
    """Item a's first turn answers empty (rejected), every other turn its item; each reply reports its tokens and $0.01."""
    return transport(lambda task, s, turn: {"label": "" if task.item == "a" and turn == 1 else label_of(task)},
                     reported={"model": "m", "requestId": "r",
                               "usage": {"input": 100, "output": 10, "cacheRead": 50, "cacheWrite": 0, "costUsd": 0.01}})


LADDER = Ladder(("small", "big"))
ONE = Limits(turns=1, sessions=1)


class Pick(Job):
    name = "pick"
    prompt = "parse/algorithm-classify"
    submit_description = "the chosen colour"
    submit_schema = args_schema({"colour": {"type": "string"}, "reason": {"type": "string", "pattern": r"\S"}}, ("colour", "reason"))

    def __init__(self, *args, things=("a",), **kwargs):
        self.things = [Thing(k) for k in things]
        super().__init__(*args, **kwargs)

    def candidates(self):
        return self.things

    def render(self, item):
        return f"ITEM {item.key}: answer red or blue"

    def checks(self, item, args):
        return [] if args["colour"] in ("red", "blue") else [f"colour {args['colour']!r} is not red or blue"]

    def empty(self):
        return {}

    def apply(self, state, item, record):
        state[item.key] = record.decision


def submit(colour, reason="r"):
    return {"tool": "submit", "args": {"colour": colour, "reason": reason}}


def spawned(answer, budget=None, reported=None, start=Tier("scripted", "small", "low"), ladder=LADDER):
    """Every tier answers by answer(model, task, session, turn) on its own transport; reported(tier): what its replies report."""
    def at(tier):
        return transport(lambda task, s, t: answer(tier.model, task, s, t), reported=reported(tier) if reported else None)
    return Spawned(at(start), start, budget, at, ladder)
