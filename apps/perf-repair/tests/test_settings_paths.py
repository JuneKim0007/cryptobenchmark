"""A path a settings file names: perfrepair.yaml's through paths.against (~/ expanded, joined, resolved); a global.yaml's test set where
Kotlin finds it (paths.beside: joined to the file's folder, nothing expanded or resolved)."""
from types import SimpleNamespace

import pytest

from perfrepair.config.load import Loaded
from perfrepair.device.delta_config import _test_set
from perfrepair.device.selection import relocated
from cryptobench.shared.settings import authored
from cryptobench.shared.errors.input_error import InputError

HOME_FILE = "t.yaml"


@pytest.fixture
def home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    return home


def test_a_setting_with_dotdot_is_the_real_folder(tmp_path):
    (tmp_path / "s").mkdir()
    loaded = SimpleNamespace(settings={"k": "../x.yaml"}, file=tmp_path / "s/perfrepair.yaml")
    assert Loaded._file_value(loaded, SimpleNamespace(key="k", path=True)) == (tmp_path / "x.yaml").resolve()


def test_a_home_value_of_a_test_set_stays_beside_the_base_in_relocated(tmp_path, home):
    base = tmp_path / "global.yaml"
    base.write_text("selection: {testSet: ~/t.yaml}\n")
    assert relocated(authored.read(base))["selection"]["testSet"] == str(tmp_path / "~" / HOME_FILE)


# id, the global.yaml's test set value (a test set file sits at ~/t.yaml and beside the config) -> the delta plan's test set, or its refusal
@pytest.mark.parametrize("value, found", [
    pytest.param("~/t.yaml", "delta_unconfigured: {tmp}/global.yaml names test set '~/t.yaml', not a file; a delta plans with the stored "
                 "test set", id="a-home-value-is-not-expanded"),
    pytest.param("t.yaml", "{tmp}/t.yaml", id="a-relative-value-stays-beside-its-config"),
])
def test_delta_test_set(tmp_path, home, value, found):
    (home / HOME_FILE).write_text("")
    (tmp_path / "t.yaml").write_text("")
    try:
        got = str(_test_set(tmp_path / "global.yaml", authored.Authored(tmp_path / "global.yaml", {"selection": {"testSet": value}})))
    except InputError as e:
        got = str(e)
    assert got.replace(str(tmp_path), "{tmp}") == found
