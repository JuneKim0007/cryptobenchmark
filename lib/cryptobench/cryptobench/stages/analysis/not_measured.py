"""Planned timed cases the final benchmark.json lacks, whatever lost them: the device, the conversion or the merge."""


from cryptobench.shared.settings.energy_capture import capture
from cryptobench.shared.document.document import read_yaml
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.document.document import read_json


def timed(prepared):
    document = read_yaml(prepared)
    default = capture(document.get("run"))
    return [case["id"] for case in document.get("cases") or [] if capture(case, default) != "dry"]


def missing(prepared, benchmark):
    measured = {case["id"] for case in read_json(benchmark).get("cases") or []}
    return [case for case in timed(prepared) if case not in measured]


def report(prepared, benchmark):
    for case in missing(prepared, benchmark):
        process_log.crypto_log(None, "not_measured", case)
