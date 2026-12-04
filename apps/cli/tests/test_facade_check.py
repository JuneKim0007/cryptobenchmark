"""The facade's check over a tree of files; the parse-only JVM step is stubbed except in the tests that name it real."""
import re
import shutil
import subprocess
import sys

import pytest
import yaml

from cryptobench.shared import paths
from testkit import repo_files

ROOT = paths.code_root()
from facade import check as check_module
from facade.check import check
from facade.tree import OVERRIDDEN, PACKAGED, direction_problems
from testkit.compare import Matches

APP_MANIFEST = '<manifest package="demo"><application /></manifest>'


@pytest.fixture
def tree(tmp_path, monkeypatch):
    (tmp_path / "global.yaml").write_text("schemaVersion: 1\nselection: {testSet: set.yaml}\n")
    (tmp_path / "set.yaml").write_text("schemaVersion: 1\n")
    app = tmp_path / "app"
    (app / "src/main").mkdir(parents=True)
    (app / "build.gradle").write_text("apply plugin: 'com.android.application'\n")
    (app / "src/main/AndroidManifest.xml").write_text(APP_MANIFEST)
    (tmp_path / "p.yaml").write_text(yaml.safe_dump({"apps": {"targets": [str(app)]}}))
    (tmp_path / "s.yaml").write_text("schemaVersion: 1\nresults: r\ncrypto: {config: global.yaml}\nllm: {config: p.yaml}\n")
    monkeypatch.setattr(check_module, "parse_all", lambda files: [
        {"global": str(f), "testSet": str(f.parent / yaml.safe_load(f.read_text()).get("selection", {}).get("testSet", "set.yaml")), "bundled": [],
         "sources": [{"path": layer, "sha256": "x"} for layer in yaml.safe_load(f.read_text()).get("layers", [])] + [{"path": f.name, "sha256": "x"}]}
        for f in files])
    return tmp_path


def p_yaml(change):
    """Edits the llm side's perfrepair.yaml in place."""
    def edit(tree, _patch):
        config = yaml.safe_load((tree / "p.yaml").read_text())
        change(config, tree)
        (tree / "p.yaml").write_text(yaml.safe_dump(config))
    return edit


def text(name, content):
    return lambda tree, _patch: (tree / name).write_text(content) and None


def unlink(name):
    return lambda tree, _patch: (tree / name).unlink()


def own_screening(content):
    def change(config, tree):
        from perfrepair.surface import SCREENING
        (tree / "own.yaml").write_text(SCREENING.read_text() if content is None else content)
        config["device"] = {"screening": {"catalog": "own.yaml"}}
    return p_yaml(change)


def composed(tree, patch):
    from cryptobench.shared.settings import authored
    patch.setattr(authored.config_check, "parsed", lambda _file: {"resolved": {"schemaVersion": 1, "selection": {"testSet": "set.yaml"}}, "sources": []})
    (tree / "base.yaml").write_text("schemaVersion: 1\nselection: {testSet: set.yaml}\n")
    (tree / "global.yaml").write_text("schemaVersion: 1\nlayers: [base.yaml]\n")


def lookups_set(tree, patch):
    patch.setenv("CRYPTOBENCH_CONFIG", str(tree / "no-such-global.yaml"))
    patch.setenv("PERFREPAIR_CONFIG", str(tree / "no-such-perfrepair.yaml"))
    patch.setenv("HOME", str(tree / "no-home"))


def example_copy(tree, patch):
    """A copy of the committed settings index template beside a copy of the config/ layout it names; returns the copied index."""
    repository, copy = paths.repo(), paths.repo(tree / "repo")
    shutil.copytree(repository.benchmark_config, copy.benchmark_config)
    settings = yaml.safe_load(repo_files.PERFREPAIR_EXAMPLE.read_text())
    settings["apps"]["targets"] = [str(tree / "app")]
    copy.perf_repair_config.mkdir(parents=True)
    copy.perfrepair_settings.write_text(yaml.safe_dump(settings))
    index = copy.facade_example.parent / "settings.yaml"
    index.parent.mkdir(parents=True)
    shutil.copy(repository.facade_example, index)
    return index


def good(checked, tree):
    catalogs = [n for n in checked.nodes if n.kind == "catalog"]
    return (checked.problems, [n.key for n in checked.nodes if n.kind != "catalog"], {n.status for n in catalogs},
            sorted({n.path.name for n in catalogs} & {"screening.yaml", "setup-catalog.yaml"}), [n.key for n in catalogs if not n.digest])


def layered(checked, tree):
    nodes = {n.key: n for n in checked.nodes if n.kind != "catalog"}
    return checked.problems, nodes["layers[0]"].path, nodes["layers[0]"].holder.key, nodes["crypto.config"].digest


def overridden(checked, tree):
    from perfrepair.surface import SCREENING
    catalogs = {n.path: n.status for n in checked.nodes if n.kind == "catalog"}
    return checked.problems, catalogs[tree / "own.yaml"], SCREENING in catalogs


def example_resolved(checked, tree):
    resolved = {n.key: n.path for n in checked.nodes if n.kind != "catalog"}
    copy = paths.repo(tree / "repo")
    # the example's global.yaml names its test set itself: read strictly, never the stub's default
    return (checked.problems, (resolved["results"], resolved["crypto.config"], resolved["llm.config"]),
            yaml.safe_load(copy.default_global.read_text())["selection"]["testSet"])


def example_paths(tree):
    copy = paths.repo(tree / "repo")
    return [], (copy.default_results, copy.default_global, copy.perfrepair_settings), "testsets/default_predefined.yaml"


def layered_value(tree):
    from cryptobench.shared.results import run_inputs
    digest = run_inputs.config_digest(tree / "global.yaml")
    assert digest is not None
    return [], tree / "base.yaml", "crypto.config", digest


# id, the tree's change (an example row returns its own index), the read of the check, its value (a callable takes the tree)
RESOLVED = [
    ("good-tree-no-problem-every-catalog", None, good,
     ([], ["settings", "results", "crypto.config", "selection.testSet", "llm.config", "apps.targets[0]"], {PACKAGED},
      ["screening.yaml", "setup-catalog.yaml"], [])),
    ("config-known-by-digest-composition-lists-layers", composed, layered, layered_value),
    ("screening-override-listed-overridden", own_screening(None), overridden, ([], OVERRIDDEN, False)),
    ("a-lookup-cannot-decide-the-check", lookups_set, lambda c, t: (c.problems, {n.key: n.path for n in c.nodes}["llm.config"]),
     lambda t: ([], t / "p.yaml")),
    ("example-copy-checks-clean-in-a-config-layout", example_copy, example_resolved, example_paths),
]


@pytest.mark.parametrize("change, read, value", [pytest.param(*row[1:], id=row[0]) for row in RESOLVED])
def test_resolved(tree, monkeypatch, change, read, value):
    index = (change(tree, monkeypatch) if change else None) or tree / "s.yaml"
    found = read(check(index), tree)
    assert found == (value(tree) if callable(value) else value)


def problems(which):
    """The check's problems a row compares: its only one, its first, all of them, or the direction problems of its nodes."""
    return {"only": lambda c: c.problems if len(c.problems) == 1 else [c.problems], "first": lambda c: c.problems[:1],
            "all": lambda c: c.problems, "direction": lambda c: direction_problems(c.nodes)}[which]


# id, the tree's change, which problems, a pattern one of them matches whole ({f}: the tree's p.yaml, {t}: the tree, {s}: its s.yaml)
REFUSED = [
    ("missing-path-names-key-and-holder", unlink("global.yaml"), "only", r"missing_file: {t}/global\.yaml \(crypto\.config in {s}\)"),
    ("results-may-be-absent-not-its-parent", text("s.yaml", "schemaVersion: 1\nresults: no/such/r\ncrypto: {config: global.yaml}\nllm: {config: p.yaml}\n"),
     "only", r"missing_file: .*the folder of results.*"),
    *((f"moved-key-{key}", text("p.yaml", content), "only", re.escape(f"placement: {key} is no perfrepair.yaml key; set {place}") + ".*")
      for key, content, place in [
          ("paths.results", "paths: {results: there}\n", "results in the settings index"),
          ("device.benchmark.config", "device: {benchmark: {config: g.yaml}}\n", "crypto.config in the settings index"),
          ("apps.benchmarkConfig", "apps: {benchmarkConfig: g.yaml}\n", "crypto.harnessConfig in the settings index"),
          ("run.id", "run: {id: one}\n", "run.id in the settings index"),
          ("run.onExisting", "run: {onExisting: resume}\n", "run.onExisting in the settings index")]),
    ("wrong-file-selection", text("p.yaml", "selection: {testSet: x}\n"), "all", r"placement: selection in {f} belongs in the global\.yaml.*"),
    ("wrong-file-crypto", text("p.yaml", "crypto: {config: x}\n"), "all", r"placement: crypto in {f} belongs in the settings index.*"),
    ("wrong-file-unknown-key", text("p.yaml", "apps: {names: []}\n"), "all", r"unknown_key: apps\.names in {f}.*"),
    ("no-targets-before-any-phase", text("p.yaml", "{}\n"), "first", r"no_targets: apps\.targets is unset.*"),
    ("bad-screening-override-caught-by-its-parser", own_screening("schemaVersion: 99\n"), "first", r"invalid: device\.screening\.catalog.*"),
    ("llm-side-at-a-crypto-file-sideways", p_yaml(lambda config, _t: config.update(device={"screening": {"catalog": "global.yaml"}})),
     "all", r"direction: .*sideways.*"),
    ("test-set-back-at-its-config-upward", text("global.yaml", "schemaVersion: 1\nselection: {testSet: global.yaml}\n"), "all",
     r"direction: .*points up.*"),
    ("targets-file-at-the-index-upward", p_yaml(lambda config, _t: config["apps"].update(targets="s.yaml")), "all", r"direction: .*points up.*"),
    ("both-sides-one-file-sideways", text("s.yaml", "schemaVersion: 1\nresults: r\ncrypto: {config: p.yaml}\nllm: {config: p.yaml}\n"),
     "direction", r".*sideways.*"),
]


@pytest.mark.parametrize("change, which, pattern", [pytest.param(*row[1:], id=row[0]) for row in REFUSED])
def test_refused(tree, monkeypatch, change, which, pattern):
    index = (change(tree, monkeypatch) if change else None) or tree / "s.yaml"
    found = problems(which)(check(index))
    names = {"f": re.escape(str(tree / "p.yaml")), "t": re.escape(str(tree)), "s": re.escape(str(tree / "s.yaml"))}
    want = Matches(pattern.replace("{f}", names["f"]).replace("{t}", names["t"]).replace("{s}", names["s"]))
    assert (found == [want]) if which in ("only", "first") else (want in found), found


@pytest.mark.gradle
def test_pipeline_refuses_a_typo_with_one_line_before_any_build(tmp_path):
    (tmp_path / "set.yaml").write_text("schemaVersion: 1\n")
    (tmp_path / "global.yaml").write_text("schemaVersion: 1\nselection: {testSet: set.yaml}\nrnu: {seed: 1}\n")
    done = subprocess.run([sys.executable, str(ROOT / "apps/benchmark-runner/pipeline.py"), "--config", str(tmp_path / "global.yaml"), "--device",
                           "--results", str(tmp_path / "r")], capture_output=True, text=True, check=False)
    assert done.returncode == 78 and done.stderr.strip().startswith("error: unknown_section: global.yaml: ")
    assert "\n" not in done.stderr.strip() and not (tmp_path / "r").exists()
