"""The fake_pipeline marker only sets knobs through the fixture: a marked test that does not use it is a collection error."""
import types

import pytest

from testkit import plugin


def item(marked, fixtures):
    return types.SimpleNamespace(nodeid="t.py::t", fixturenames=fixtures,
                                 get_closest_marker=lambda name: object() if marked and name == "fake_pipeline" else None)


@pytest.mark.parametrize("marked, fixtures, refused", [(True, ["fake_pipeline"], False), (True, ["tmp_path"], True), (False, ["tmp_path"], False)],
                         ids=["marked-with-fixture", "marked-without-fixture", "unmarked"])
def test_the_fake_pipeline_marker_needs_its_fixture(marked, fixtures, refused):
    if refused:
        with pytest.raises(pytest.UsageError, match="fake_pipeline marker"):
            plugin.pytest_collection_modifyitems([item(marked, fixtures)])
    else:
        plugin.pytest_collection_modifyitems([item(marked, fixtures)])


@pytest.mark.fake_pipeline(heal=True)
def test_a_marked_test_s_knobs_are_set(fake_pipeline):
    import os
    assert os.environ["FAKE_HEAL"] == "1"
