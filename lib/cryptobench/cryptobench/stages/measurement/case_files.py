"""Each case's pulled benchmarkData kept at process-N/cases/<case>.json; the process's benchmarkData.json merged from those files; order.txt, the
process's launch order."""


from cryptobench.shared import paths
from cryptobench.shared.document.json_dump import json_text
from cryptobench.shared.document.write import write_text
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.document.document import read_json


def path(into, case):
    return paths.Measurement(into).case(case)


def opened(into):
    """The process's cases/; an earlier run's moved aside with its unit when this run published (layout.supersede)."""
    paths.Measurement(into).cases.mkdir(parents=True, exist_ok=True)


def ordered(into, cases):
    """The order this process launches its cases in, one id per line."""
    write_text(paths.Measurement(into).order, "".join(f"{case}\n" for case in cases))
    process_log.progress("order", paths.Measurement(into).order)


def merge(into, cases, data):
    """data from the kept files of cases, in their order: the first case's context, every case's benchmarks."""
    documents = [read_json(path(into, case)) for case in cases]
    write_text(data, json_text({"context": documents[0].get("context") or {},
                                "benchmarks": [benchmark for document in documents for benchmark in document.get("benchmarks") or []]}))
