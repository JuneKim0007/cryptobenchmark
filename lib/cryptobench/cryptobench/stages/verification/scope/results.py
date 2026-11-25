"""After ScopedInterop: the device's verdicts into scoped-plan.yaml."""
from cryptobench.shared.document.document import read_yaml
from cryptobench.shared.document.dump import dump_yaml
from cryptobench.shared.document.write import write_text
from cryptobench.shared.errors.coded import Coded

CHECKED = ("passed", "unchecked")


class ScopeResultError(Coded):
    pass


def merge(plan_path, interop_path):
    plan = read_yaml(plan_path)
    verdicts = read_yaml(interop_path)
    for record in plan["scopes"]:
        if record["status"] != "compiled":
            continue
        verdict = verdicts.get(record["id"])
        if verdict is None:
            raise ScopeResultError(f"missing_verdict: scope {record['id']} compiled but has no line in {interop_path}")
        record["interop"]["result"] = verdict["interop"]
        if verdict.get("reason"):
            record["interop"]["reason"] = verdict["reason"]
        record["status"] = "checked" if verdict["interop"] in CHECKED else verdict["interop"]
    write_text(plan_path, dump_yaml(plan))
    return plan
