"""A host BenchKt that dies keeps the rows it wrote: one bench_failed problem; with no row written the run fails as before. Each BenchKt
measures in the order.txt written from the one listing."""
import json, pathlib, types

import pytest

from cryptobench.stages.measurement import benchmark  # noqa: E402
from cryptobench.stages.measurement.session import blocks, variant_order  # noqa: E402
from failure import reported  # noqa: E402
from cryptobench.shared.log.problems import kept_in

OPTIONS = types.SimpleNamespace(stacktrace=False, stream=False)
DOCUMENT = {"run": {"processRepetitions": 1, "orderSeed": 1}}
ONE_BLOCK = lambda folder: blocks.Blocks(folder, 10, 1, {}, None, lambda _entry: [], {})
LISTED = ["Mac_H_fixed", "Mac_H_notFixed", "Digest_D_fixed", "Digest_D_notFixed", "Cipher_C_fixed"]
ORDER = variant_order.chosen(1)[0]


def listing(bench):
    """A gradle_runner.run fake: ListCasesKt prints LISTED, BenchKt is bench."""
    def run(arguments, *options, main_class, **keywords):
        return list(LISTED) if main_class == "ListCasesKt" else bench(arguments, *options, main_class=main_class, **keywords)
    return run


def dying(rows):
    @listing
    def run(arguments, *_options, failed, **_keywords):
        into = pathlib.Path(arguments.split()[3])
        if rows:
            (into / "benchmark.json").write_text(json.dumps({"runtime": {}, "cases": rows}))
        failed("error: Execution failed for task ':run'")
        return []
    return run


def test_rows_written_before_the_jvm_died_are_kept_and_the_death_is_a_problem(tmp_path, monkeypatch):
    monkeypatch.setattr(benchmark.gradle_runner, "run", dying([{"id": "a"}]))
    with kept_in([]) as problems:
        written = benchmark.host_cases(OPTIONS, DOCUMENT, "c", "t", "e", tmp_path, tmp_path, {}, problems, ONE_BLOCK(tmp_path), ORDER)
    assert json.loads(written[0].read_text())["cases"] == [{"id": "a"}]
    assert problems == ["bench_failed: error: Execution failed for task ':run'"]


def test_a_death_before_any_row_fails_the_run_and_an_earlier_runs_file_is_not_taken_for_this_ones(tmp_path, monkeypatch):
    (tmp_path / "benchmark.json").write_text("{}")
    monkeypatch.setattr(benchmark.gradle_runner, "run", dying([]))
    with pytest.raises(SystemExit) as stopped, reported():
        benchmark.host_cases(OPTIONS, DOCUMENT, "c", "t", "e", tmp_path, tmp_path, {}, [], ONE_BLOCK(tmp_path), ORDER)
    assert stopped.value.code == 1


def test_a_host_rerun_keeps_the_recorded_blocks_and_benches_only_the_rest(tmp_path, monkeypatch):
    benched = []

    def bench(arguments, *_options, failed, **_keywords):
        into = pathlib.Path(arguments.split()[3])
        if into.name == "process-3" and not benched.count("stop"):
            benched.append("stop")
            raise KeyboardInterrupt()
        benched.append(into.name)
        into.mkdir(parents=True, exist_ok=True)
        (into / "benchmark.json").write_text(json.dumps({"runtime": {}, "cases": [{"id": "a"}]}))
        return []
    monkeypatch.setattr(benchmark.gradle_runner, "run", listing(bench))
    monkeypatch.setattr(benchmark.passes, "merge_runs", lambda *_arguments: None)
    document, in_blocks = {"run": {"processRepetitions": 3, "orderSeed": 1}}, blocks.Blocks(tmp_path, 1, 3, {"code": "c"}, None, lambda _entry: [], {})
    with pytest.raises(KeyboardInterrupt):
        benchmark.host_cases(OPTIONS, document, "c", "t", "e", tmp_path, tmp_path, {}, [], in_blocks, ORDER)
    written = benchmark.host_cases(OPTIONS, document, "c", "t", "e", tmp_path, tmp_path, {}, [], in_blocks, ORDER)
    assert benched == ["process-1", "process-2", "stop", "process-3"]
    assert [p.parent.name for p in written] == ["process-1", "process-2", "process-3"]
    assert sorted(p.name for p in (tmp_path / "blocks").iterdir()) == ["block-1.yaml", "block-2.yaml", "block-3.yaml"]


def test_one_listing_orders_every_repetition_and_each_bench_jvm_reads_its_order_txt(tmp_path, monkeypatch):
    calls = []

    def bench(arguments, *_options, main_class, properties, **_keywords):
        calls.append((main_class, arguments, properties))
        if main_class == "ListCasesKt":
            return list(LISTED)
        into = pathlib.Path(arguments.split()[3])
        (into / "benchmark.json").write_text(json.dumps({"runtime": {}, "cases": [{"id": "a"}]}))
        return []
    monkeypatch.setattr(benchmark.gradle_runner, "run", bench)
    monkeypatch.setattr(benchmark.passes, "merge_runs", lambda *_arguments: None)
    document = {"run": {"processRepetitions": 3, "orderSeed": 1}, "bundledProviders": [{"artifact": "g:a:1", "create": "P"}]}
    in_blocks = lambda: blocks.Blocks(tmp_path, 1, 3, {}, None, lambda _e: [], {})
    benchmark.host_cases(OPTIONS, document, "c", "t", "e", tmp_path, tmp_path / "prep", {}, [], in_blocks(), ORDER)
    process = lambda n: tmp_path / f"process-{n}"
    assert calls == [("ListCasesKt", f"c t e {tmp_path / 'prep'}", ["-PbundledArtifacts=g:a:1"])] + [
        ("BenchKt", f"c t e {process(n)} {tmp_path / 'prep'} {process(n) / 'order.txt'}", ["-PbundledArtifacts=g:a:1"]) for n in (1, 2, 3)]
    for n in (1, 2, 3):
        assert (process(n) / "order.txt").read_text().split() == ORDER(n, LISTED)
    assert ORDER(1, LISTED) != ORDER(2, LISTED)

    calls.clear()
    benchmark.host_cases(OPTIONS, document, "c", "t", "e", tmp_path, tmp_path / "prep", {}, [], in_blocks(), ORDER)
    assert calls == []
