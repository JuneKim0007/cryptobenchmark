"""The runner digest's import closure: transitive, relative and lazy imports, package __init__s, nothing outside cryptobench."""
import types

from cryptobench.shared.digest.imports import closure
from cryptobench.shared.results import identity


def written(path, text=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def library(tmp_path):
    lib = tmp_path / "lib"
    written(lib / "cryptobench/__init__.py")
    written(lib / "cryptobench/shared/__init__.py")
    written(lib / "cryptobench/shared/device.py", "from .names import TRACE\n")
    written(lib / "cryptobench/shared/names.py", "TRACE = 'rails.pftrace'\n")
    written(lib / "cryptobench/shared/unused.py")
    runner = written(lib / "cryptobench/stages/run.py", "import json\nfrom cryptobench.shared import device\n"
                                                         "def late():\n    import cryptobench.shared.lazy\n")
    written(lib / "cryptobench/stages/__init__.py")
    written(lib / "cryptobench/shared/lazy.py")
    return lib, runner


def test_the_closure_follows_absolute_relative_and_lazy_imports_with_their_packages(tmp_path):
    lib, runner = library(tmp_path)
    reached = {p.relative_to(lib.resolve()).as_posix() for p in closure(lib, [runner])}
    assert reached == {"cryptobench/__init__.py", "cryptobench/shared/__init__.py", "cryptobench/shared/device.py", "cryptobench/shared/names.py",
                       "cryptobench/shared/lazy.py", "cryptobench/stages/__init__.py"}


def test_a_module_the_runner_reaches_changes_the_runner_digest_and_one_it_does_not_never(tmp_path):
    lib, _ = library(tmp_path)
    written(tmp_path / "timed/Bench.kt")
    repo = types.SimpleNamespace(root=tmp_path, library=lib, timed_code=("timed/*",), runner_code=("lib/cryptobench/stages/**/*.py",), runner_left_out=())
    before = identity.code(repo)
    written(lib / "cryptobench/shared/unused.py", "EDITED = 1\n")
    assert identity.code(repo) == before
    written(lib / "cryptobench/shared/names.py", "TRACE = 'rails.perfetto-trace'\n")
    assert identity.changed({"code": before}, {"code": identity.code(repo)}) == ["code.runner"]


def test_an_import_added_to_the_graph_brings_its_module_into_the_digest(tmp_path):
    lib, _ = library(tmp_path)
    written(tmp_path / "timed/Bench.kt")
    repo = types.SimpleNamespace(root=tmp_path, library=lib, timed_code=("timed/*",), runner_code=("lib/cryptobench/stages/**/*.py",), runner_left_out=())
    before = identity.code(repo)["runner"]
    written(lib / "cryptobench/shared/names.py", "from cryptobench.shared import unused\nTRACE = 'rails.pftrace'\n")
    assert identity.code(repo)["runner"] != before
    written(lib / "cryptobench/shared/unused.py", "EDITED = 1\n")
    after = identity.code(repo)["runner"]
    written(lib / "cryptobench/shared/unused.py", "EDITED = 2\n")
    assert identity.code(repo)["runner"] != after


def test_the_checkouts_runner_digest_holds_the_device_layer_the_rails_names_and_the_codes():
    from cryptobench.shared import paths
    from cryptobench.shared.digest.tree import globbed
    repo = paths.repo()
    files, _ = globbed(repo.root, repo.runner_code, repo.runner_left_out)
    reached = {p.relative_to(repo.root).as_posix() for p in files + closure(repo.library, [f for f in files if f.suffix == ".py"])}
    assert {"lib/cryptobench/cryptobench/shared/device/adb.py", "lib/cryptobench/cryptobench/shared/paths/names.py",
            "lib/cryptobench/cryptobench/shared/errors/codes.yaml", "apps/benchmark-runner/energy/rails/excluded.yaml",
            "lib/cryptobench/cryptobench/shared/settings/defaults.yaml"} <= reached
