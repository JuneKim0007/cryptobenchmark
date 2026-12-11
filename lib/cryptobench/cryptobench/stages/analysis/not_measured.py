"""Planned timed cases the final benchmark.json lacks, whatever lost them: the device, the conversion or the merge."""


from cryptobench.shared.settings.energy_capture import capture
from cryptobench.shared.document.document import read_yaml
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.document.document import read_json
from cryptobench.shared.results.rows import row_ids


def timed(prepared):
    document = read_yaml(prepared)
    default = capture(document.get("run"))
    return [case["id"] for case in document.get("cases") or [] if capture(case, default) != "dry"]


def missing(prepared, benchmark):
    measured = row_ids(read_json(benchmark))
    return [case for case in timed(prepared) if case not in measured]


def report(prepared, benchmark):
    for case in missing(prepared, benchmark):
        process_log.crypto_log(None, "not_measured", case)
