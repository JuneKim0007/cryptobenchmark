"""The decision engine and the job template end to end on the scripted transport: what each run asks, commits, logs and raises,
across runs that resume, change the prompt, the tier or the model, hit a cap or a limit, crash or are refused."""
import hashlib
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import pytest
from testkit.flows.perf_repair.model import first_candidate, label_charter, LIBRARY, logged
from testkit.flows.perf_repair.recorded import with_results
from testkit.flows.perf_repair.steps import Keep
from select_data import APP, doc, dossier, linked, solo

from cryptobench.shared.errors.failures import AgentFailed
from perfrepair.validation.failed import ValidationFailed
from cryptobench.shared.log.event import END, START
from cryptobench.shared.paths import GroupingTree, RunTree
from perfrepair.ai.attempt.escalate import next_tier
from perfrepair.ai.log.attempt_log import AttemptLog
from perfrepair.ai.log.where import Where
from perfrepair.ai.model.tier import Tier
from perfrepair.ai.parse.grouping_assign.kind import charter as assign_charter
from perfrepair.ai.review.job import ReviewJob
from perfrepair.ai.runtime.engine.ask import Limits
from perfrepair.ai.runtime.engine.budget import Budget, SpendCapReached
from perfrepair.ai.runtime.engine.charter_file import CharterMismatch
from perfrepair.ai.runtime.engine.decide import decide
from perfrepair.ai.runtime.engine.kind import Unreplayable
from perfrepair.ai.runtime.engine.outbox import Outbox, OutboxError, active_fingerprint, active_outbox
from perfrepair.ai.runtime.gateway.claude import GATEWAY as CLAUDE, MODELS as CLAUDE_MODELS
from perfrepair.ai.runtime.gateway.spawn import Spawned
from perfrepair.ai.runtime.prompt import PromptLibrary
from perfrepair.ai.tools.registry import Registry
from perfrepair.data_handler.inbound.__main__ import main as inbound
from perfrepair.dto.charter import read_charter
from perfrepair.dto.decision import OutboxRecord
from perfrepair.dto.change import PairDiff
from perfrepair.dto.dossier import Estimate, Option
from perfrepair.dto.prompt import CorrectionPrompt, TaskPrompt
from perfrepair.dto.unit import PairInterop, Stay, UnitDossiers
from perfrepair.ai.select.command import select_units
from perfrepair.ai.select.units import UnitSource
from perfrepair.check.apps import check_repair
from cryptobench.shared.document.document import read_json
from perfrepair.grouping.__main__ import main as grouping
from perfrepair.log import attach
from cryptobench.shared.log.events_read import read_events
from testkit.capture import log_records
from testkit.compare import Band
from testkit.fakes.transport import transport
from testkit.flows.label_engine import LADDER, ONE, LabelKind, Pick, billed, label_of, labelled, spawned, submit


class Broken(LabelKind):
    def validate(self, state, records):
        return ["broken"]


class Refusing(LabelKind):
    """Refuses item b's label: a decision that fails validation on its own."""
    def validate(self, state, records):
        return ["b's label is refused"] if state.seen.get("b") else super().validate(state, records)


class Unapplied(LabelKind):
    """Cannot apply item b's decision: a validator's bug."""
    def apply(self, state, item, record):
        if item.key == "b" and record.decision:
            raise Unreplayable("b does not apply")
        super().apply(state, item, record)


class Interrupting(LabelKind):
    """Interrupted while item b's decision is validated: between apply and commit."""
    def validate(self, state, records):
        if state.seen.get("b"):
            raise KeyboardInterrupt
        return super().validate(state, records)


class Counting(LabelKind):
    """Counts its validations."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.calls = 0

    def validate(self, state, records):
        self.calls += 1
        return super().validate(state, records)


def append_fails_at(seq):
    """The outbox's write of record seq fails, as a full disk would."""
    def change(patch):
        real = Outbox.append
        patch.setattr(Outbox, "append", lambda box, record: (_ for _ in ()).throw(OSError(28, "disk full")) if record.seq == seq
                      else real(box, record))
    return change


@dataclass(frozen=True)
class Patched:
    """A change for the whole flow, made through monkeypatch before its first step."""
    change: Callable


def no_replace(patch):
    """Select's state refuses any replace: a pick that fails validation on its own."""
    real = UnitSource.state_problems
    patch.setattr(UnitSource, "state_problems", lambda self, state: (["a replace is refused"] if any(
        r.decision == "replace" for r in state.replacements.values()) else real(self, state)))


V1 = label_charter({"type": "object"})
V2 = label_charter({"type": "object", "title": "v2"})
OPUS, HAIKU = Tier("claude", "opus", "low"), Tier("claude", "haiku", "low")


def upper(task, *_):
    return {"label": label_of(task).upper()}


def empty(*_):
    return {"label": ""}


@dataclass
class Ran:
    tmp: Path
    agents: list = field(default_factory=list)
    lines: list = field(default_factory=list)
    states: list = field(default_factory=list)
    jobs: list = field(default_factory=list)
    events: list = field(default_factory=list)
    raised: list = field(default_factory=list)
    err: str = ""
    kept: dict = field(default_factory=dict)
    kinds: list = field(default_factory=list)
    app: Path = None
    warned: list = field(default_factory=list)

    def records(self, sub=""):
        return active_outbox(self.tmp / sub).records()

    def hashes(self, fingerprint):
        return files_of(self.tmp / "outbox" / fingerprint)

    def rewritten(self, fingerprint):
        """The files of an outbox kept before that differ now, or went."""
        before, now = self.kept[fingerprint], self.hashes(fingerprint)
        return sorted(name for name in before if now.get(name) != before[name])

    def changes(self, n=-1):
        return [line for line in self.lines[n] if line.startswith("charter changed")]

    def saved(self):
        return json.loads((self.tmp / "state.json").read_text())


def mutated(step, out, folder):
    """A step that is no model run: a Keep, or a mutation of the folder (what it returns is kept in out.lines)."""
    if isinstance(step, Keep):
        out.kept[step.name] = step.read(folder)
    else:
        out.lines.append(step(folder))


def files_of(folder):
    """Each file of a folder and its sha256."""
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.iterdir()) if p.is_file()}


def call(step, out, run):
    """run() under the step's expected raise, if any; the raise is kept for the row's read."""
    if step.get("raises") is None:
        return run()
    kind, match = step["raises"]
    with pytest.raises(kind, match=match) as raised:
        run()
    out.raised.append(raised.value)


def labels(tmp, steps):
    """Each step decides the label kind: answer (or a whole agent), its transport knobs, the charter, limits, limit."""
    out = Ran(tmp)
    for step in steps:
        if not isinstance(step, dict):
            mutated(step, out, tmp)
            continue
        agent = step.get("agent") or transport(step.get("answer", labelled), **step.get("knobs", {}))
        kind, lines = step.get("kind", LabelKind)(tmp, step.get("keys", "abc")), []
        out.kinds.append(kind)
        out.agents.append(agent)
        out.lines.append(lines)
        handler = Warned(out.warned)
        logging.getLogger("perfrepair").addHandler(handler)
        try:
            with log_records("events") as events:
                call(step, out, lambda: out.states.append(decide(kind, step.get("charter", V1), agent, tmp, step.get("limits", Limits()),
                                                                 limit=step.get("limit"), echo=lines.append)))
        finally:
            logging.getLogger("perfrepair").removeHandler(handler)
        out.events.append(events)
    return out


class Warned(logging.Handler):
    def __init__(self, into):
        super().__init__(logging.WARNING)
        self.into = into

    def emit(self, record):
        self.into.append(record.getMessage())


def evented(tmp, steps):
    """The label kind on the billed transport, into the run's events."""
    out = Ran(tmp)
    (tmp / "role").mkdir()
    for step in steps:
        attach()
        attach(tmp)
        answer = billed()
        decide(LabelKind(tmp / "role"), V1, answer, tmp / "role", limit=step.get("limit"), where=Where("grouping", "assign"),
               echo=lambda _: None)
        out.events.append(read_events(RunTree(tmp).log.events))
    return out


def assign(tmp, steps):
    """grouping assign (dry-run) on the recorded results, built; each step's argv after the folder, or a mutation."""
    run = with_results(tmp / "run")
    assert inbound(["--device-results", str(run)]) == 0 and grouping(["build", "--device-results", str(run)]) == 0
    out = Ran(run)
    for step in steps:
        if not isinstance(step, dict):
            mutated(step, out, tmp)
            continue
        call(step, out, lambda: out.states.append(grouping(["assign", "--device-results", str(run), "--agent", "dry-run", *step["argv"]])))
        out.agents.append(active_fingerprint(GroupingTree(run).root) if (GroupingTree(run).root / "outbox").is_dir() else None)
    return out


def verdict(word, reason="ok"):
    return {"tool": "verdict", "args": {"verdict": word, "reason": reason}}


def jobs(tmp, steps):
    """Each step runs a Pick (answer, limits, budget, reported, things, start tier and ladder) under tmp/<root>, its reviewer one tier
    up when review holds the reviewer's limits; the run's events are kept."""
    out = Ran(tmp)
    for step in steps:
        if not isinstance(step, dict):
            mutated(step, out, tmp)
            continue
        root = tmp / step.get("root", "")
        s = spawned(step.get("answer", lambda *_: submit("red")), step.get("budget"), step.get("reported"),
                    step.get("start", Tier("scripted", "small", "low")), step.get("ladder", LADDER))
        registry, reviewer = Registry(), None
        if "review" in step:
            reviewer = ReviewJob(s.at(next_tier(s.tier, s.ladder)), LIBRARY,
                                 AttemptLog(root, "review", Where("test", "review"), echo=lambda _: None), registry, step["review"])
        job = Pick(s, LIBRARY, AttemptLog(root, "pick", Where("test", "pick"), echo=lambda _: None), registry, step.get("limits", Limits()),
                   store=root / "pick", reviewer=reviewer, things=step.get("things", ("a",)))
        out.jobs.append(job)
        with log_records("events") as events:
            call(step, out, lambda: out.states.append(job.run().asked))
        out.events.append(events)
    return out


def write_log(tmp, doc):
    path = tmp / "log/ai/pick.yaml"
    path.parent.mkdir(parents=True)
    path.write_text(doc)


def fails(error):
    def answer(*_):
        raise error
    return answer


def tool_then_fails(model, task, session, turn):
    if turn == 1:
        return {"tool": "list_groups", "args": {}}
    raise AgentFailed("claude_cli_failed", "usage limit")


def replies(*answers):
    found = iter(answers)
    return lambda *_: next(found)


def half_record(fingerprint=None):
    def write(tmp):
        box = active_outbox(tmp).directory if fingerprint is None else tmp / "outbox" / fingerprint
        (box / "000002.json.tmp").write_text("{half")
    return write


def outbox_kept(fingerprint):
    return Keep(fingerprint, lambda tmp: files_of(tmp / "outbox" / fingerprint))


def flat_record(tmp):
    (tmp / "outbox").mkdir()
    (tmp / "outbox" / "000001.json").write_text(json.dumps(OutboxRecord(1, "a", "decided", 1, 1, {"label": "old"}).to_json()))


def active_names(name):
    def write(tmp):
        (tmp / "outbox").mkdir(exist_ok=True)
        (tmp / "outbox" / "active").write_text(f"{name}\n")
    return write


def raises_on_open(error, match):
    def read(tmp):
        with pytest.raises(error, match=match):
            active_outbox(tmp)
    return read


def charter_tampered(tmp):
    path = tmp / "outbox" / V1.fingerprint / "charter.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "inputs": "tampered"}))


def charter_bytes(out):
    return (out.tmp / "outbox" / V1.fingerprint / "charter.json").read_bytes()


def overriding(tmp, relative, extra):
    folder = tmp / "prompts"
    (folder / relative).parent.mkdir(parents=True)
    (folder / relative).write_text((PromptLibrary.load().source(relative.removesuffix(".system.md"))).read_text() + extra)
    return folder


def typo(tmp):
    (tmp / "typo" / "parse").mkdir(parents=True)
    (tmp / "typo" / "parse" / "grouping-asign.system.md").write_text("x")


def asked(out):
    """Every task text the first job's tiers were sent, in tier order."""
    return [m.text for tier in out.jobs[0].spawned.tiers.values() for _, _, m in tier.conversations.turns]


def turns(agent):
    return [(s, t, type(m)) for s, t, m in agent.turns]


def selected(tmp, steps):
    """Select over the dossiers a step writes (dossiers, units, no_options, perf, or a whole document), then its answer; review puts a
    reviewer one tier up that answers by review."""
    out = Ran(tmp)
    app = tmp / APP
    for step in steps:
        if not isinstance(step, dict):
            mutated(step, out, app)
            continue
        if "dossiers" in step:
            app.mkdir(parents=True, exist_ok=True)
            (app / "app.json").write_text(json.dumps({"root": str(tmp.resolve())}))
            written = step.get("doc") or doc(*step["dossiers"], units=step.get("units"), no_options=step.get("no_options", ()))
            (app / "dossiers.json").write_text(json.dumps({**written, **({"perfMode": step["perf"]} if "perf" in step else {})}))
        if "answer" not in step:
            continue
        agent = transport(step["answer"])
        spawned_at = agent
        if "review" in step:
            def at(tier, select=agent, review=transport(step["review"])):
                return select if tier.model == "small" else review
            spawned_at = Spawned(agent, Tier("scripted", "small", "low"), None, at, LADDER)
        out.agents.append(agent)
        call(step, out, lambda: out.states.append(select_units(tmp, APP, spawned_at, LIBRARY, step.get("limits", Limits()),
                                                               review="review" in step, echo=lambda _: None)))
    out.app = app
    return out


def pick_option(option, reason="timeNs ratio 0.62, pImprove 0.99"):
    return {"tool": "submit", "args": {"option": option, "reason": reason}}


def edited_record(change):
    def edit(app):
        record = active_outbox(app / "replace").path(1)
        doc_ = read_json(record)
        change(doc_["decision"]["replacements"])
        record.write_text(json.dumps(doc_))
    return edit


def drop_provider(rows):
    rows[0]["edits"] = [e for e in rows[0]["edits"] if e["kind"] != "set_provider"]


def replaced(o):
    return read_json(o.app / "replacements.json")


def rows_of(o):
    return {r["scope"]: r for r in replaced(o)["replacements"]}


def bad_scope_line():
    bad = doc(A)
    bad["dossiers"][0]["scope"]["line"] = 99
    return bad


A = dossier()
C = dossier(file="src/Pair.kt", options=(Option("R1", "TypeA|ALG-A/MODE-X|P2", {"ivLength": 12, "tagMode": "full"}, "pass",
                                               (Estimate("timeNs", 0.8, 0.99, 40, "OP1 key 128 input 1024"),)),),
            sinks=("local",), key_source="derived")
NONE_SCOPE = dossier(file="src/Lone.kt").key
WIRE = dossier(file="src/Wire.kt", sinks=("network",), key_source="derived")
LONE = dossier(file="src/Lone.kt", options=())
STAYS = UnitDossiers(linked(A, LONE), (A,), (Stay(LONE.key, LONE.current, "no_alternative"),),
                     (PairInterop("TypeA|ALG-A/MODE-X|P1", "TypeA|ALG-A/MODE-X|P2", "pass"),))
LEAVES = dossier(options=(Option("R1", "TypeA|X|P2", {}, "pass", (Estimate("timeNs", 0.6, 0.99, 9, "c"),), change="local-edit",
                                 diff=PairDiff("same", "same", "bytes", "persist"), outputChanges=True),))
ACCEPT = verdict("accept")


ROUTES = {"labels": labels, "billed": evented, "assign": assign, "jobs": jobs, "select": selected}
SPEND = {"input": 4, "output": 4}


def spend_cap(used):
    return Budget("apps.replace.budget", 100000, spend=5, used=used)


# id, route, steps (dicts, or a mutation of the folder), the read of the run, its value
FLOWS = [
    # the label kind
    ("each-item-a-fresh-conversation-and-one-commit", "labels", [{}],
     lambda o: (o.states[0].seen, o.agents[0].started, [r.outcome for r in o.records()]),
     ({"a": "a", "b": "b", "c": "c"}, 3, ["decided"] * 3)),
    ("a-limit-mid-run-records-nothing-for-the-item-and-a-resume-asks-it", "labels",
     [{"knobs": {"limit_at": (2,)}, "raises": (AgentFailed, "claude_cli_failed: usage limit reached")}, {}],
     lambda o: (o.agents[1].started, o.states[0].seen, {r.outcome for r in o.records()}),
     (2, {"a": "a", "b": "b", "c": "c"}, {"decided"})),
    ("a-limit-mid-run-keeps-the-items-before-it", "labels",
     [{"knobs": {"limit_at": (2,)}, "raises": (AgentFailed, "claude_cli_failed: usage limit reached")}],
     lambda o: [(r.item, r.outcome) for r in o.records()], [("a", "decided")]),
    ("a-limit-after-a-rejected-turn-does-not-drop-the-item", "labels",
     [{"keys": "a", "answer": empty, "knobs": {"limit_at": (2,)}, "raises": (AgentFailed, None)}],
     lambda o: (o.records(), logged(o.tmp, "labels")), ([], [])),
    ("a-rejection-reasks-the-conversation-then-respawns-then-drops", "labels",
     [{"keys": "a", "answer": empty, "limits": Limits(turns=2, sessions=2)}],
     lambda o: (o.agents[0].started, len(o.agents[0].turns), [line for line in o.agents[0].turns[1][2].text.splitlines() if "REJECTED" in line],
                o.records()[0].outcome, len(o.records()[0].problems), o.states[0].seen, logged(o.tmp, "labels")[0]["reason"]["problems"][0][:4]),
     (2, 4, ["YOUR ANSWER WAS REJECTED:"], "dropped", 4, {"a": None}, "s1t1")),
    ("a-refusal-ends-the-session-and-the-next-opens-with-the-task", "labels",
     [{"keys": "a", "knobs": {"refuse_at": (1,)}, "limits": Limits(turns=3, sessions=2)}],
     lambda o: (turns(o.agents[0]), o.agents[0].started, o.states[0].seen, o.records()[0].outcome,
                (o.records()[0].session, o.records()[0].turn)),
     ([(1, 1, TaskPrompt), (2, 1, TaskPrompt)], 2, {"a": "a"}, "decided", (2, 1))),
    ("no-correction-follows-a-refusal", "labels",
     [{"keys": "a", "answer": empty, "knobs": {"refuse_at": (2, 4)}, "limits": Limits(turns=3, sessions=2)}],
     lambda o: (turns(o.agents[0]), o.records()[0].outcome),
     ([(1, 1, TaskPrompt), (1, 2, CorrectionPrompt), (2, 1, TaskPrompt), (2, 2, CorrectionPrompt)], "dropped")),
    ("a-crash-never-repeats-or-loses-a-decision", "labels",
     [{"knobs": {"crash_at": (2,)}, "raises": (RuntimeError, "connection lost")}, half_record(), {}],
     lambda o: (o.agents[1].started, [r.item for r in o.records()], o.states[0].version), (2, ["a", "b", "c"], 3)),
    ("a-limit-stops-early-and-the-next-call-resumes", "labels", [{"limit": 1}, {}],
     lambda o: (o.agents[0].started, len(o.records())), (1, 3)),
    ("a-decision-that-fails-validation-on-its-own-is-committed-dropped-and-the-loop-goes-on", "labels", [{"kind": Refusing}, {"kind": Refusing}],
     lambda o: ([(r.item, r.outcome, r.problems) for r in o.records()], len(o.raised), o.agents[1].started,
                [(e["item"], e["outcome"], e.get("reason", {}).get("source")) for e in logged(o.tmp, "labels")]),
     ([("a", "decided", ()), ("b", "dropped", ("b's label is refused",)), ("c", "decided", ())], 0, 0,
      [("a", "decided", None), ("b", "dropped", "validation"), ("c", "decided", None)])),
    ("a-decision-that-does-not-apply-is-not-committed-and-asked-again", "labels",
     [{"kind": Unapplied, "raises": (Unreplayable, "b does not apply")}, {"kind": Unapplied, "raises": (Unreplayable, "b does not apply")}],
     lambda o: ([r.item for r in o.records()], o.agents[1].started), (["a"], 1)),
    ("a-crash-ends-the-model-run-with-its-end-event", "labels", [{"knobs": {"crash_at": (2,)}, "raises": (RuntimeError, "connection lost")}],
     lambda o: [(e.event, e.outcome) for e in o.events[0] if e.event in (START, END)], [(START, "opened"), (END, "bug")]),
    ("an-interrupt-between-validate-and-commit-commits-nothing-and-a-rerun-asks-again", "labels",
     [{"kind": Interrupting, "raises": (KeyboardInterrupt, None)}, {}],
     lambda o: ([r.item for r in o.records()], o.agents[1].started, [e["item"] for e in logged(o.tmp, "labels")]),
     (["a", "b", "c"], 2, ["a", "b", "b", "c"])),
    ("a-failed-commit-commits-nothing-and-its-paid-attempt-is-logged", "labels", [Patched(append_fails_at(2)), {"raises": (OSError, "disk full")}],
     lambda o: ([r.item for r in o.records()], [e["item"] for e in logged(o.tmp, "labels")]), (["a"], ["a", "b"])),
    ("each-decision-is-validated-once", "labels", [{"kind": Counting}], lambda o: o.kinds[0].calls, 4),
    ("an-inconsistent-state-stops-the-engine", "labels", [{"kind": Broken, "answer": {"label": "x"}, "raises": (ValidationFailed, "broken")}],
     lambda o: str(o.raised[0]), "labels: 1 problem(s)\n- broken"),
    # the outbox per charter fingerprint
    ("a-first-run-opens-the-fingerprint-outbox-and-marks-it-active", "labels", [{}],
     lambda o: (sorted(o.hashes(V1.fingerprint)), (o.tmp / "outbox" / "active").read_text(), active_outbox(o.tmp).fingerprint, o.changes()),
     (["000001.json", "000002.json", "000003.json", "charter.json"], V1.fingerprint + "\n", V1.fingerprint, [])),
    ("the-same-prompt-resumes-its-outbox", "labels", [{"limit": 1}, {}],
     lambda o: (o.agents[1].started, o.changes(), len(o.records())), (2, [], 3)),
    ("a-changed-prompt-starts-a-new-outbox-and-leaves-the-old-byte-for-byte", "labels",
     [{}, outbox_kept(V1.fingerprint), {"charter": V2, "answer": upper}],
     lambda o: (o.rewritten(V1.fingerprint), o.agents[1].started, o.changes(), o.saved()),
     ([], 3, [f"charter changed: outbox {V1.fingerprint} → {V2.fingerprint} (3 records kept in {V1.fingerprint}, 0 resumed)"],
      {"a": "A", "b": "B", "c": "C"})),
    ("reverting-resumes-the-old-outbox-and-rebuilds-the-projections", "labels",
     [{"limit": 2}, {"charter": V2, "answer": upper}, outbox_kept(V2.fingerprint), {}],
     lambda o: (o.rewritten(V2.fingerprint), o.agents[2].started, o.saved(), o.changes()),
     ([], 1, {"a": "a", "b": "b", "c": "c"},
      [f"charter changed: outbox {V2.fingerprint} → {V1.fingerprint} (3 records kept in {V2.fingerprint}, 2 resumed)"])),
    ("reverting-again-asks-nothing", "labels", [{"limit": 2}, {"charter": V2, "answer": upper}, {}, {"charter": V2}],
     lambda o: (o.agents[3].started, o.saved()), (0, {"a": "A", "b": "B", "c": "C"})),
    ("records-outside-a-fingerprint-folder-are-an-error", "labels",
     [flat_record, raises_on_open(OutboxError, "outbox_unversioned"), {"raises": (OutboxError, "outbox_unversioned")}],
     lambda o: len(o.raised), 1),
    ("a-crash-on-a-new-fingerprint-resumes-it-without-touching-the-old", "labels",
     [{}, outbox_kept(V1.fingerprint), {"charter": V2, "knobs": {"crash_at": (2,)}, "raises": (RuntimeError, "connection lost")},
      half_record(V2.fingerprint), {"charter": V2}],
     lambda o: (o.agents[2].started, o.changes(), [r.item for r in o.records()], o.rewritten(V1.fingerprint)),
     (2, [], ["a", "b", "c"], [])),
    ("an-active-file-naming-a-missing-or-outside-folder-is-an-error", "labels",
     [active_names("0123456789ab"), raises_on_open(OutboxError, "outbox_missing"), {"raises": (OutboxError, "outbox_missing")},
      active_names("../elsewhere"), raises_on_open(OutboxError, "outbox_active_invalid")],
     lambda o: len(o.raised), 1),
    ("each-record-carries-the-tier-asked-and-the-model-that-answered-it", "labels",
     [{"agent": Spawned(transport(labelled), OPUS), "limit": 1}],
     lambda o: (Tier.from_json(o.records()[0].tier), o.records()[0].answered,
                {k: v for k, v in json.loads(active_outbox(o.tmp).path(1).read_text()).items() if k in ("schemaVersion", "answered")},
                json.loads(active_outbox(o.tmp).path(1).read_text())["tier"]["model"]),
     (OPUS, "scripted", {"schemaVersion": 3, "answered": "scripted"}, "opus")),
    ("another-tier-keeps-the-outbox-and-each-record-its-tier", "labels",
     [{"agent": Spawned(transport(labelled), OPUS), "limit": 1}, {"agent": Spawned(transport(labelled), HAIKU), "limit": 1}],
     lambda o: (active_fingerprint(o.tmp), o.changes(), [Tier.from_json(r.tier) for r in o.records()], len({r.item for r in o.records()})),
     (V1.fingerprint, [], [OPUS, HAIKU], 2)),
    ("a-resume-with-the-same-values-or-nothing-left-to-ask-is-silent", "labels",
     [{"agent": Spawned(transport(labelled), OPUS), "limit": 1}, {"agent": Spawned(transport(labelled), OPUS)}],
     lambda o: (o.warned, len(o.records())), ([], 3)),
    ("charter-json-holds-what-the-fingerprint-hashes", "labels", [{}],
     lambda o: (lambda doc: (doc["fingerprint"], read_charter(doc).fingerprint, doc["system"]["text"], doc["schema"],
                             doc["correction"]["text"], doc["inputs"]))(json.loads(charter_bytes(o))),
     (V1.fingerprint, V1.fingerprint, V1.system.text, V1.schema, V1.correction.text, V1.inputs)),
    ("a-resume-keeps-a-matching-charter-json-and-refuses-a-changed-one", "labels",
     [{"limit": 1}, outbox_kept(V1.fingerprint), {"limit": 1}, Keep("resumed", lambda tmp: files_of(tmp / "outbox" / V1.fingerprint)),
      charter_tampered, {"raises": (CharterMismatch, "charter_mismatch")}],
     lambda o: (len(o.raised), [n for n in ("charter.json",) if o.kept[V1.fingerprint][n] != o.kept["resumed"][n]]), (1, [])),
    # the engine's events
    ("each-attempt-is-one-event-pointing-to-its-log-entry-with-no-text", "billed", [{}],
     lambda o: (lambda attempts: ([(e.item, e.outcome, e.data["calls"], e.data["rejected"]) for e in attempts],
                                  [(e.ref, e.kind, e.stage, e.step, "ITEM" in json.dumps(e.to_json())) for e in attempts],
                                  [entry["item"] for entry in logged(o.tmp / "role", "labels")],
                                  attempts[0].costUsd, attempts[0].tokens["input"], attempts[0].data["problems"]))(
         [e for e in o.events[0] if e.event == "decision"]),
     ([("a", "decided", 2, 1), ("b", "decided", 1, 0), ("c", "decided", 1, 0)],
      [(f"log/ai/labels.yaml#{n}", "model", "grouping", "assign", False) for n in (1, 2, 3)], ["a", "b", "c"], 0.02, 200,
      ["label is empty"])),
    ("a-step-starts-with-what-is-pending-and-ends-with-counts", "billed", [{"limit": 2}, {}],
     lambda o: (lambda first, started: ((first[0].event, first[0].outcome, first[0].data["pending"]), first[-1].event,
                                        first[-1].data["counts"], (started.outcome, started.data["committed"], started.data["pending"]),
                                        len(logged(o.tmp / "role", "labels"))))(
         [e for e in o.events[0] if e.stage == "grouping"], [e for e in o.events[1] if e.event == "start"][-1]),
     (("start", "opened", 2), "end", {"decided": 2, "dropped": 0, "committed": 2, "left": 1}, ("resumed", 2, 1), 3)),
    # grouping assign's charter on the recorded results
    ("changing-the-effort-keeps-the-assign-outbox", "assign", [{"argv": ["--effort", "low"]}, {"argv": ["--effort", "max"]}],
     lambda o: (o.states, len(set(o.agents)), o.agents[0]), ([0, 0], 1, assign_charter(PromptLibrary.load()).fingerprint)),
    ("an-override-decides-into-a-new-outbox-beside-the-default", "assign",
     [{"argv": []}, lambda tmp: overriding(tmp, "parse/grouping-assign.system.md", "\nOVERRIDE"),
      {"argv": ["--prompts", "{prompts}"]}],
     lambda o: (o.agents, sorted(p.name for p in (GroupingTree(o.tmp).root / "outbox").iterdir() if p.is_dir())),
     lambda tmp: ([assign_charter(PromptLibrary.load()).fingerprint, assign_charter(PromptLibrary.load(tmp / "prompts")).fingerprint],
                  sorted([assign_charter(PromptLibrary.load()).fingerprint, assign_charter(PromptLibrary.load(tmp / "prompts")).fingerprint]))),
    ("a-prompt-typo-file-exits-2-before-any-work", "assign", [typo, {"argv": ["--prompts", "{typo}"], "raises": (SystemExit, None)}],
     lambda o: (o.raised[0].code, [line for line in o.err.splitlines() if "prompt_unknown" in line], sorted(p.name for p in GroupingTree(o.tmp).root.iterdir())),
     lambda tmp: (2, [f"perfrepair.grouping: error: prompt_unknown: {tmp}/typo/parse/grouping-asign.system.md matches no prompt in prompts.yaml "
                      "(known: parse/algorithm-classify.system.md, parse/grouping-assign.system.md, review.system.md, select.system.md, "
                      "shared/rejection.turn.md)"], ["items.json", "profiles.json", "screen.json"])),
    # the job template
    ("the-log-is-opened-even-when-the-job-asks-nothing", "jobs", [{"things": ()}],
     lambda o: (o.states, sorted(p.name for p in (o.tmp / "log/ai").iterdir()), logged(o.tmp, "pick")), ([0], ["pick.yaml"], [])),
    ("the-log-is-appended-never-rewritten-and-numbers-on-across-runs", "jobs",
     [{"answer": lambda *_: submit("red", reason="first line\n- not an entry\n  third")}, Keep("log", lambda tmp: (tmp / "log/ai/pick.yaml").read_text()),
      {"answer": lambda *_: submit("blue"), "things": ("a", "b")}],
     lambda o: ([(e["n"], e["item"]) for e in logged(o.tmp, "pick")], logged(o.tmp, "pick")[0]["submitted"]["reason"],
                # the first run's log, whole, is what the second run's starts with
                (o.tmp / "log/ai/pick.yaml").read_text().split(o.kept["log"], 1)[0], len(o.kept["log"])),
     ([(1, "a"), (2, "b")], "first line\n- not an entry\n  third", "", Band(lo=1))),
    ("an-empty-whole-document-log-is-taken-over", "jobs",
     [lambda tmp: write_log(tmp, "schemaVersion: 1\njob: pick\nattempts: []\n"), {}],
     lambda o: [e["n"] for e in logged(o.tmp, "pick")], [1]),
    ("the-log-is-written-when-the-provider-fails", "jobs",
     [{"answer": fails(AgentFailed("claude_cli_failed", "usage limit")), "raises": (AgentFailed, "usage limit")}],
     lambda o: ([(e["outcome"], "usage limit" in e["error"]) for e in logged(o.tmp, "pick")], o.records("pick")),
     ([("failed", True)], [])),
    ("an-interrupt-is-logged-as-interrupted-and-raised", "jobs", [{"answer": fails(KeyboardInterrupt), "raises": (KeyboardInterrupt, None)}],
     lambda o: [(e["outcome"], e["error"], "reason" in e) for e in logged(o.tmp, "pick")], [("interrupted", "KeyboardInterrupt", False)]),
    ("a-provider-failure-on-a-later-turn-keeps-the-earlier-turns-and-their-tokens", "jobs",
     [{"answer": tool_then_fails, "budget": Budget("apps.replace.budget", 100000, spend=10**6),
       "reported": lambda tier: {"usage": {"input": 3, "output": 4, "costUsd": 0.5}}, "raises": (AgentFailed, "usage limit")}],
     lambda o: (lambda e: (e["outcome"], [t["status"] for t in e["turns"]], e["tokens"]["input"], e["costUsd"], o.jobs[0].spawned.budget.used))(
         logged(o.tmp, "pick")[0]),
     ("failed", ["tool"], 3, 0.5, 7)),
    ("submit-runs-the-checks-and-its-problem-is-the-next-turn", "jobs",
     [{"answer": lambda model, task, s, turn: submit("green") if turn == 1 else submit("blue")}],
     lambda o: (lambda e: (o.states[0], o.jobs[0].run().state["a"]["colour"], [c["ok"] for c in e["calls"]], e["calls"][0]["problem"],
                           e["outcome"], e["submitted"]["colour"]))(logged(o.tmp, "pick")[0]),
     (1, "blue", [False, True], "colour 'green' is not red or blue", "decided", "blue")),
    ("repass-stops-at-two-then-escalates-then-drops", "jobs", [{"answer": lambda *_: submit("green"), "limits": ONE}],
     lambda o: (o.states[0], [e["tier"]["model"] for e in logged(o.tmp, "pick")], [e["reason"]["source"] for e in logged(o.tmp, "pick")],
                [line for line in asked(o)[2].splitlines() if "was refused" in line], [line for line in asked(o)[3].splitlines() if "EARLIER" in line],
                [(r.outcome, r.tier["model"]) for r in o.records("pick")]),
     (1, ["small"] * 3 + ["big"] * 3, ["checks"] * 6,
      ["EARLIER ATTEMPTS (fix what each was refused for)", "  - attempt 1 was refused: checks: s1t1: colour 'green' is not red or blue",
       "  - attempt 2 was refused: checks: s1t1: colour 'green' is not red or blue"], [], [("dropped", "big")])),
    ("an-escalated-answer-records-the-tier-and-the-model-that-gave-it", "jobs",
     [{"answer": lambda model, *_: submit("red") if model == "big" else submit("green"), "limits": ONE}],
     lambda o: (o.states[0], [(r.outcome, r.tier["model"], r.answered) for r in o.records("pick")]), (1, [("decided", "big", "scripted")])),
    ("a-call-outside-the-schema-is-a-problem-not-a-run", "jobs",
     [{"answer": replies({"tool": "submit", "args": {"colour": 3}}, {"tool": "submit", "args": {"colour": "red"}}, submit("red"))}],
     lambda o: (lambda e: (o.states[0], e["turns"][0]["problems"], len(e["calls"]), e["calls"][0]["problem"]))(logged(o.tmp, "pick")[0]),
     (1, ["args.colour is not a string"], 2, "reason is missing")),
    ("a-read-tool-answers-and-the-model-then-submits", "jobs", [{"answer": replies({"tool": "list_groups", "args": {}}, submit("red"))}],
     lambda o: (lambda e: (o.states[0], [t["status"] for t in e["turns"]], e["calls"][0]["tool"]))(logged(o.tmp, "pick")[0]),
     (1, ["tool", "accepted"], "list_groups")),
    ("another-model-keeps-the-outbox-and-asks-no-decided-item-again", "jobs",
     [{"start": Tier("scripted", "small", "high"), "reported": lambda tier: {"model": f"{tier.model}-answered"}},
      {"start": Tier("scripted", "other", "high"), "reported": lambda tier: {"model": f"{tier.model}-answered"}, "things": ("a", "b")}],
     lambda o: (o.jobs[0].charter.fingerprint == o.jobs[1].charter.fingerprint, o.states, [len(j.spawned.conversations.turns) for j in o.jobs],
                [(r.item, r.tier["model"], r.answered) for r in o.records("pick")]),
     (True, [1, 1], [1, 1], [("a", "small", "small-answered"), ("b", "other", "other-answered")])),
    ("a-spend-cap-reached-keeps-the-paid-decision-and-stops-before-the-next", "jobs",
     [{"budget": spend_cap(0), "things": ("a", "b"), "reported": lambda tier: {"usage": SPEND},
       "raises": (SpendCapReached, "^spend_cap_reached: .*spendCap is 5")}],
     lambda o: (o.raised[0].halts, len(o.jobs[0].spawned.conversations.turns), len(logged(o.tmp, "pick")),
                [r.item for r in o.records("pick")]), (True, 1, 1, ["a"])),
    ("a-spend-cap-already-passed-stops-before-any-model-call", "jobs",
     [{"budget": spend_cap(6), "things": ("a", "b"), "reported": lambda tier: {"usage": SPEND},
       "raises": (SpendCapReached, "^spend_cap_reached: .*spendCap is 5")}],
     lambda o: (o.raised[0].halts, len(o.jobs[0].spawned.conversations.turns), len(logged(o.tmp, "pick")),
                [r.item for r in o.records("pick")]), (True, 0, 0, [])),
    ("one-command-shares-one-spend-count-across-the-job-its-reviewer-and-cache-tokens", "jobs",
     [{"answer": lambda model, task, *_: verdict("accept") if task.name == "review" else submit("red"),
       "budget": Budget("apps.replace.budget", 10**6, spend=150), "review": Limits(), "things": ("a", "b"),
       "reported": lambda tier: {"usage": {"input": 10, "output": 10, "cacheRead": 30, "cacheWrite": 30, "costUsd": 0.25}},
       "raises": (SpendCapReached, r"used 160 tokens \(\$0.5000")}],
     lambda o: (o.jobs[0].spawned.budget.used, len(logged(o.tmp, "review")), len(logged(o.tmp, "pick")), [r.item for r in o.records("pick")]),
     (160, 1, 1, ["a"])),
    ("an-uncoded-failure-s-attempt-and-job-end", "jobs", [{"answer": fails(TypeError("t")), "raises": (TypeError, "t")}],
     lambda o: ([e["outcome"] for e in logged(o.tmp, "pick")], [e.outcome for e in o.events[0] if e.event == END]), (["bug"], ["bug"])),
    ("the-job-s-end-names-failed", "jobs",
     [{"answer": fails(AgentFailed("claude_cli_failed", "usage limit")), "raises": (AgentFailed, None)}, {"root": "ok"}],
     lambda o: [[e.outcome for e in events if e.event == END] for events in o.events], [["failed"], ["ok"]]),
    ("the-job-s-end-names-interrupted", "jobs", [{"answer": fails(KeyboardInterrupt()), "raises": (KeyboardInterrupt, None)}, {"root": "ok"}],
     lambda o: [[e.outcome for e in events if e.event == END] for events in o.events], [["interrupted"], ["ok"]]),
    ("a-failure-past-the-cap-raises-the-failure-not-the-cap", "jobs",
     [{"answer": tool_then_fails, "budget": Budget("apps.replace.budget", 100000, spend=5), "reported": lambda tier: {"usage": {"input": 9}},
       "raises": (AgentFailed, "usage limit")}],
     lambda o: (type(o.raised[0]), o.jobs[0].spawned.budget.used), (AgentFailed, 9)),
    ("the-worst-case-is-six-attempts-on-two-models-then-a-person", "jobs",
     [{"answer": lambda *_: submit("green"), "limits": ONE, "start": Tier("claude", CLAUDE_MODELS[0], "low"), "ladder": CLAUDE.ladder}],
     lambda o: ([(e["tier"]["model"], e["tier"]["effort"]) for e in logged(o.tmp, "pick")], [(r.outcome, r.tier["model"]) for r in o.records("pick")]),
     ([(CLAUDE_MODELS[0], "low")] * 3 + [(CLAUDE_MODELS[1], "low")] * 3, [("dropped", CLAUDE_MODELS[1])])),
    ("a-reviewer-that-never-answers-makes-at-most-six-attempts-of-its-own", "jobs",
     [{"answer": lambda model, task, *_: verdict("maybe", "?") if task.name == "review" else submit("red"), "limits": ONE, "review": ONE,
       "start": Tier("claude", CLAUDE_MODELS[0], "low"), "ladder": CLAUDE.ladder}],
     lambda o: ([e["tier"]["model"] for e in logged(o.tmp, "review")], ["unidentified" in r.decision for r in o.records("pick")],
                len(logged(o.tmp, "pick"))),
     ([CLAUDE_MODELS[1]] * 3 + [CLAUDE_MODELS[2]] * 3, [True], 1)),
    ("an-unidentified-record-names-the-reviewer-as-its-decider", "jobs",
     [{"answer": lambda model, task, *_: verdict("unidentified", "not visible") if task.name == "review" else submit("red"),
       "review": Limits(), "reported": lambda tier: {"model": f"{tier.model}-model"}}],
     lambda o: [(r.decision, r.tier["model"], r.answered) for r in o.records("pick")], [({"unidentified": "not visible"}, "big", "big-model")]),
    # select, and its reviewer one tier up
    ("a-pick-becomes-rows-whose-edits-risks-and-metrics-code-wrote", "select",
     [{"dossiers": (A,), "no_options": [(NONE_SCOPE, "none_available")], "answer": pick_option("C1")}],
     lambda o: (replaced(o)["sources"], rows_of(o)[A.key]["option"], rows_of(o)[A.key]["risks"], [e["kind"] for e in rows_of(o)[A.key]["edits"]],
                rows_of(o)[A.key]["edits"][1]["parameters"], rows_of(o)[A.key]["deciding"], [(e["submitted"], e["app"]) for e in logged(o.tmp, "select")],
                set(replaced(o)["replacements"][0])),
     ({NONE_SCOPE: "static", A.key: "llm"}, "TypeA|ALG-A/MODE-X|P2", ["persisted_data", "key_compatibility"], ["set_provider", "pin_parameters"],
      {"ivLength": 12, "tagMode": "full"}, ["timeNs"], [({"option": "C1", "reason": "timeNs ratio 0.62, pImprove 0.99"}, APP)],
      {"scope", "decision", "option", "edits", "risks", "reason", "deciding", "accepted", "needs"})),
    ("none-keeps-every-member-and-an-unknown-alias-is-corrected", "select",
     [{"dossiers": (A,), "answer": [pick_option("R1", "r"), pick_option("none", "unsure")]}],
     lambda o: ([(r["decision"], r["reason"]) for r in replaced(o)["replacements"]], logged(o.tmp, "select")[0]["calls"][0]["problem"]),
     ([("keep", "unsure")], "option 'R1' is not one of C1, C2, C3, none")),
    ("an-item-never-settled-is-a-fallback-keep-after-repass-and-escalation", "select",
     [{"dossiers": (A,), "answer": pick_option("C9"), "limits": Limits(1, 1)}],
     lambda o: ([(r["decision"], r["reason"][:9]) for r in replaced(o)["replacements"]], len(logged(o.tmp, "select")), replaced(o)["sources"],
                len([c for e in logged(o.tmp, "select") for c in e["calls"]]), [c["problem"] for e in logged(o.tmp, "select") for c in e["calls"] if "|" in c["problem"]]),
     ([("keep", "dropped: ")], 3, {A.key: "fallback"}, Band(lo=1), [])),
    ("a-unit-pick-writes-a-row-per-member-and-a-rerun-asks-nothing", "select",
     [{"dossiers": (A, C), "units": [linked(A, C)], "answer": first_candidate}, {"answer": pick_option("none")}],
     lambda o: ({k: r["decision"] for k, r in rows_of(o).items()}, o.agents[1].started), ({A.key: "replace", C.key: "replace"}, 0)),
    ("a-changed-dossier-is-asked-again-and-its-old-record-stays-history", "select",
     [{"dossiers": (A,), "answer": pick_option("C1")},
      {"dossiers": (A,), "perf": ["latency", "throughput", "memAlloc", "energy"], "answer": pick_option("none")}],
     lambda o: (o.agents[1].started, len(active_outbox(o.app / "replace").records()), replaced(o)["replacements"][0]["decision"]), (1, 2, "keep")),
    ("a-scope-that-left-the-dossiers-replays-without-its-row", "select",
     [{"dossiers": (A, WIRE), "answer": pick_option("C1")}, {"dossiers": (WIRE,), "answer": pick_option("none")}],
     lambda o: (list(o.states[1].replacements), o.agents[1].started), ([WIRE.key], 0)),
    ("a-unit-that-regrouped-is-a-new-item-and-its-old-record-adds-no-row", "select",
     [{"dossiers": (A, C), "units": [linked(A, C)], "answer": first_candidate}, {"dossiers": (A, C), "answer": pick_option("none")}],
     lambda o: (o.agents[1].started, {r.decision for r in o.states[1].replacements.values()}), (2, {"keep"})),
    ("a-member-that-stays-is-a-static-keep-beside-its-replaced-partner", "select",
     [{"dossiers": (A,), "units": [STAYS], "no_options": [(LONE.key, "no_alternative")], "answer": pick_option("C1")}],
     lambda o: ({k: r["decision"] for k, r in rows_of(o).items()}, replaced(o)["sources"]),
     ({A.key: "replace", LONE.key: "keep"}, {A.key: "llm", LONE.key: "static"})),
    ("a-hand-edited-record-with-other-pins-is-caught", "select",
     [{"dossiers": (A,), "answer": pick_option("C1")}, edited_record(lambda rows: rows[0]["edits"][1]["parameters"].update(ivLength=16)),
      {"answer": pick_option("none"), "raises": (ValidationFailed, "not exactly the option's pins")}], lambda o: len(o.raised), 1),
    ("a-hand-edited-record-missing-a-required-kind-is-caught", "select",
     [{"dossiers": (A,), "answer": pick_option("C1")}, edited_record(drop_provider),
      {"answer": pick_option("none"), "raises": (ValidationFailed, "the option's provider needs set_provider, which is not applied")}],
     lambda o: len(o.raised), 1),
    ("a-hand-edited-record-dropping-the-options-interop-risk-is-caught", "select",
     [{"dossiers": (A,), "answer": pick_option("C3")}, Keep("risks", lambda app: read_json(app / "replacements.json")["replacements"][0]["risks"]),
      edited_record(lambda rows: rows[0]["risks"].remove("unverified_interop")),
      {"answer": pick_option("none"), "raises": (ValidationFailed, "risk unverified_interop implied by the scope or its option")}],
     lambda o: (o.kept["risks"], len(o.raised)), (["persisted_data", "key_compatibility", "unverified_interop"], 1)),
    ("a-hand-edited-record-replacing-part-of-a-unit-is-caught", "select",
     [{"dossiers": (A, C), "units": [linked(A, C)], "answer": first_candidate}, edited_record(lambda rows: rows.pop()),
      {"answer": pick_option("none"), "raises": (ValidationFailed, "some members with options have no replacement row")}],
     lambda o: len(o.raised), 1),
    ("a-pick-that-fails-validation-on-its-own-is-committed-dropped", "select",
     [Patched(no_replace), {"dossiers": (A,), "answer": pick_option("C1")}, {"answer": pick_option("none")}],
     lambda o: ([r.outcome for r in active_outbox(o.app / "replace").records()], len(o.raised), o.agents[1].started,
                [(e["outcome"], e.get("reason", {}).get("source")) for e in logged(o.tmp, "select")]),
     (["dropped"], 0, 0, [("dropped", "validation")])),
    ("a-record-that-does-not-replay-is-the-check-s-problem", "select",
     [{"dossiers": (A,), "answer": pick_option("C1")}, edited_record(lambda rows: rows[0].pop("scope"))],
     lambda o: check_repair(o.tmp)[f"{APP}/replacements.json"], ["outbox does not replay: KeyError('scope')", "outbox does not rebuild: KeyError('scope')"]),
    ("a-malformed-dossiers-file-stops-before-any-call", "select",
     [{"dossiers": (A,), "doc": bad_scope_line(), "answer": pick_option("none"), "raises": (ValidationFailed, "id is not scope_id")}],
     lambda o: o.agents[0].started, 0),
    ("a-dossier-in-no-unit-stops-before-any-call", "select",
     [{"dossiers": (A, dossier(file="src/Wire.kt")), "units": [solo(A)], "answer": pick_option("none"), "raises": (ValidationFailed, "in no unit")}],
     lambda o: o.agents[0].started, 0),
    ("a-refused-review-is-the-next-repass-reason-and-the-reviewers-tier-is-one-up", "select",
     [{"dossiers": (A,), "answer": lambda task, *_: pick_option("C2" if "EARLIER ATTEMPTS" in task.text else "C1", "fast"),
       "review": [verdict("refuse", "C2 is measured nearer this input size"), verdict("accept", "C2 is measured nearer this input size")]}],
     lambda o: ([(e["outcome"], e.get("reason"), e.get("review", {}).get("verdict")) for e in logged(o.tmp, "select")],
                [line for line in o.agents[0].turns[1][2].text.splitlines() if "was refused" in line],
                [e["tier"]["model"] for e in logged(o.tmp, "review")], [r["option"] for r in replaced(o)["replacements"]]),
     ([("refused", {"source": "review", "problems": ["C2 is measured nearer this input size"]}, "refuse"), ("decided", None, "accept")],
      ["EARLIER ATTEMPTS (fix what each was refused for)", "  - attempt 1 was refused: review: C2 is measured nearer this input size"],
      ["big", "big"], ["TypeA|ALG-A/MODE-X|P3"])),
    ("unidentified-leaves-the-item-to-a-person", "select",
     [{"dossiers": (A,), "answer": pick_option("C1", "fast"), "review": verdict("unidentified", "the sink is not visible here")}],
     lambda o: ([(r["decision"], r["reason"]) for r in replaced(o)["replacements"]], replaced(o)["sources"]),
     ([("keep", "review: the sink is not visible here")], {A.key: "fallback"})),
    ("the-reviewer-reads-the-answer-and-evidence-through-its-tools", "select",
     [{"dossiers": (A,), "answer": pick_option("C1", "fast"),
       "review": [{"tool": "read_output", "args": {}}, {"tool": "read_evidence", "args": {}}, ACCEPT]}],
     lambda o: ([(e["item"].startswith("select:"), e["label"].startswith("select src/Box.kt"), [c["tool"] for c in e["calls"]])
                 for e in logged(o.tmp, "review")], replaced(o)["replacements"][0]["decision"]),
     ([(True, True, ["read_output", "read_evidence", "verdict"])], "replace")),
    ("a-pick-that-edits-code-is-reviewed", "select", [{"dossiers": (A,), "answer": pick_option("C1", "fast"), "review": ACCEPT}],
     lambda o: (len(logged(o.tmp, "review")), bool(replaced(o)["replacements"][0]["edits"])), (1, True)),
    ("none-is-never-reviewed", "select", [{"dossiers": (A,), "answer": pick_option("none", "unsure"), "review": ACCEPT}],
     lambda o: ([(e["outcome"], "review" in e) for e in logged(o.tmp, "select")], logged(o.tmp, "review"),
                replaced(o)["replacements"][0]["decision"]), ([("decided", False)], [], "keep")),
    ("a-recommendation-edits-no-code-and-is-not-reviewed", "select",
     [{"dossiers": (LEAVES,), "doc": doc(LEAVES, max_change="local-edit"), "answer": pick_option("C1", "fast"), "review": ACCEPT}],
     lambda o: ([(r["decision"], r["edits"]) for r in replaced(o)["replacements"]], logged(o.tmp, "review")), ([("recommend", [])], [])),
]


@pytest.mark.parametrize("route, steps, read, value", [pytest.param(*row[1:], id=row[0]) for row in FLOWS])
def test_engine_flow(tmp_path, capsys, monkeypatch, route, steps, read, value):
    for s in steps:
        if isinstance(s, Patched):
            s.change(monkeypatch)
    filled = [{**s, "argv": [a.format(prompts=tmp_path / "prompts", typo=tmp_path / "typo") for a in s["argv"]]}
              if isinstance(s, dict) and "argv" in s else s for s in steps if not isinstance(s, Patched)]
    out = ROUTES[route](tmp_path, filled)
    out.err = capsys.readouterr().err
    assert read(out) == (value(tmp_path) if callable(value) else value)


def test_the_outbox_commits_whole_records_once_and_in_order(tmp_path):
    from perfrepair.ai.runtime.engine.outbox import Outbox
    box = Outbox(tmp_path / "box", "0123456789ab").open()
    first = OutboxRecord(1, "a", "decided", 1, 1, {"label": "a"})
    assert box.append(first) == first
    with pytest.raises(FileExistsError):
        box.append(first)
    (tmp_path / "box" / "000003.json").write_text(json.dumps(OutboxRecord(3, "c", "dropped", 1, 1).to_json()))
    with pytest.raises(ValueError, match="expected record 2"):
        box.records()
    with pytest.raises(ValueError, match="carries a decision"):
        OutboxRecord.from_json({**first.to_json(), "decision": None})


def test_run_inputs_join_the_fingerprint_and_none_keep_it():
    from dataclasses import replace
    with_inputs = replace(V1, inputs="1 broken")
    assert with_inputs.fingerprint != V1.fingerprint == replace(V1, inputs="").fingerprint
    assert replace(V1, inputs="1 accepted").fingerprint != with_inputs.fingerprint


def test_an_unknown_record_version_is_refused():
    with pytest.raises(ValueError, match="^unsupported_schema_version: outbox record: 2, this build reads "):
        OutboxRecord.from_json({"schemaVersion": 2, "outcome": "dropped", "seq": 1})
