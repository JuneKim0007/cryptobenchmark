"""A session's plan before anything runs: the devices adb lists, the targets resolved and grouped, each skip and notice as one line."""
from cryptobench.pipeline.orchestrator.worker import suppression_notice
from cryptobench.shared import paths
from cryptobench.shared.device import aliases, probe
from cryptobench.shared.device.adb import Device
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.log.tty import answer
from cryptobench.shared.log.stdout import label, line
from cryptobench.pipeline.orchestrator import targets
from cryptobench.pipeline.orchestrator.session_file import HOST, parse as parse_session


def resolved(session_file, config):
    """The session and its targets; config() is the run's global.yaml chain for a target naming none."""
    session = parse_session(session_file)
    adb = Device(paths.repo().gradle_root, False, False)
    adb.require_adb()
    rows = probe.enumerate_devices(adb.raw)
    known = aliases.read(paths.user_devices())
    return session, rows, known, targets.resolve(session, rows, known, config)


def lines(session, plan, results):
    out = [line(label("session"), f"{session.name} ({session.path})")]
    for target in sorted(plan.targets, key=lambda t: t.order):
        device = "host" if target.kind == HOST else f"{target.key}, adb {target.transport}, {target.form or '-'}"
        suites = ", ".join(s.stem for s in target.suites)
        out.append(line(label(f"order {target.order}"), f"{target.name} ({device}): {suites} -> {results}/<device_id>/<suite>/"))
    return out


def skip_line(name, text):
    """A skipped target as --check-session prints it and --session logs it."""
    return line(label("skipped"), f"{name}: {text}")


def notices(plan):
    """What resolve noticed, then per group of several targets parallel_unavailable (they run one after another) and host_shares_group when
    the host is one of them (it runs last in that group)."""
    out = list(plan.notices)
    for group in targets.groups(plan.targets):
        if len(group) > 1:
            out.append(f"parallel_unavailable: order {group[0].order} has {len(group)} targets; they run one after another")
            devices = [t.name for t in group if t.kind != HOST]
            if len(devices) < len(group):
                out.append(f"host_shares_group: order {group[0].order} has the host and {', '.join(devices)}; "
                           "they run one after another, the host last in this group and before any later group")
    return out


def suppressions(plan) -> list[tuple[str, str]]:
    """(target, suppress_errors_by_kind line) for each device target whose kind changes the session's --suppress-errors."""
    found = ((target.name, suppression_notice(target.name, target.kind)) for target in plan.targets)
    return [(name, text) for name, text in found if text]


def check(session_file, results, config):
    """--check-session: the plan, then each skip; runs nothing and writes nothing."""
    session, rows, known, plan = resolved(session_file, config)
    for text in probe.listing(rows, known) + lines(session, plan, results):
        answer(text)
    for text in notices(plan) + [text for _, text in suppressions(plan)]:
        process_log.coded(text)
    for name, text in plan.skipped:
        answer(skip_line(name, text))
    stop = targets.nothing_to_measure(plan)
    if stop:
        raise stop
