"""The global.yaml a run reads: --config, then CRYPTOBENCH_CONFIG, then the user's and the repository's; a named file that is missing is
missing_file naming where it was named; ~ expands; none at all is no_global_config."""
import pathlib

import pytest

from cryptobench.shared.errors.failures import CommandError
from cryptobench.stages.configuration import global_file

ENV = "CRYPTOBENCH_CONFIG"


# id, files, the environment's value, the argument, defaults present, the file read (relative to the tmp folder) or (code, whole message);
# {t} is the tmp folder
ROWS = [
    ("missing-env-named", [], "{t}/absent.yaml", None, True, ("missing_file", "missing_file: {t}/absent.yaml (CRYPTOBENCH_CONFIG)")),
    ("missing-arg-named", [], None, "{t}/absent.yaml", True, ("missing_file", "missing_file: {t}/absent.yaml (--config)")),
    ("env-when-no-arg", ["named.yaml", "other.yaml"], "named.yaml", None, True, "named.yaml"),
    ("arg-beats-env", ["named.yaml", "other.yaml"], "named.yaml", "other.yaml", True, "other.yaml"),
    ("no-default", [], None, None, False, ("no_global_config", "no_global_config: no global.yaml; pass --config, set CRYPTOBENCH_CONFIG, or keep {default}")),
    ("home-expanded-arg", ["named.yaml"], None, "~/named.yaml", True, "named.yaml"),
    ("home-expanded-env", ["named.yaml"], "~/named.yaml", None, True, "named.yaml"),
    ("home-unknown", [], None, "~nosuchuser_cb/g.yaml", True, ("missing_file", "missing_file: ~nosuchuser_cb/g.yaml (--config)")),
    ("composition-is-config", [("energy.yaml", "schemaVersion: 1\nlayers: [base.yaml]\n")], None, "energy.yaml", True, "energy.yaml"),
]


@pytest.mark.parametrize("files, env, argument, defaults, expected", [pytest.param(*row[1:], id=row[0]) for row in ROWS])
def test_global_config(tmp_path, monkeypatch, files, env, argument, defaults, expected):
    for name, text in (f if isinstance(f, tuple) else (f, "") for f in files):
        (tmp_path / name).write_text(text)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    env, argument = (v.format(t=tmp_path) if v else v for v in (env, argument))
    if env:
        monkeypatch.setenv(ENV, env)
    else:
        monkeypatch.delenv(ENV, raising=False)
    if not defaults:
        monkeypatch.setattr(pathlib.Path, "home", lambda: tmp_path / "home")
        monkeypatch.setattr(global_file.paths, "repo", lambda: global_file.paths.Repo(tmp_path / "repo"))
    if isinstance(expected, tuple):
        with pytest.raises(CommandError) as refused:
            global_file.global_config(argument)
        repository = global_file.paths.repo()
        default = repository.default_global.relative_to(repository.root)
        assert (refused.value.code, str(refused.value)) == (expected[0], expected[1].format(t=tmp_path, default=default))
    else:
        assert global_file.global_config(argument) == (tmp_path / expected).resolve()
