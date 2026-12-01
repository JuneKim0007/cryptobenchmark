"""providers.bundled as the build and the app take it: one -PbundledArtifacts property, one shell-safe instrumentation argument, and
effective.yaml recording what the app was built with."""
import json
import shlex

import pytest

from cryptobench.shared.settings import authored, bundled

CONSCRYPT = {"artifact": "org.conscrypt:conscrypt-android:2.5.3", "create": "org.conscrypt.Conscrypt#newProvider"}
TWO = "providers:\n  bundled:\n  - {artifact: 'a:b:1', create: a.B}\n  - {artifact: 'c:d:2', create: c.D, alias: null}\n"
RECORDED = "bundledProviders:\n- {artifact: 'org.conscrypt:conscrypt-android:2.5.3', create: org.conscrypt.Conscrypt#newProvider}\n"


def shipped(t, text):
    (t / "global.yaml").write_text("schemaVersion: 1\nselection: {testSet: a.yaml}\n" + text)
    return authored.read(t / "global.yaml").bundled


def argument(entries):
    arguments = bundled.instrumentation_arguments(entries)
    return arguments[:2], json.loads(shlex.split(arguments[2])[0])


def checked(t, built):
    (t / "effective.yaml").write_text(RECORDED)
    bundled.check_effective(t / "effective.yaml", built)


# id, the call on a tmp folder, its value or (BundledError, its pattern)
ROWS = [
    ("none-read", lambda t: shipped(t, ""), []),
    ("none-builds-nothing", lambda _t: bundled.gradle_properties([]), []),
    ("none-passes-nothing", lambda _t: bundled.instrumentation_arguments([]), []),
    ("artifacts-one-property", lambda t: bundled.gradle_properties(shipped(t, TWO)), ["-PbundledArtifacts=a:b:1,c:d:2"]),
    ("null-alias-dropped", lambda t: shipped(t, TWO)[1], {"artifact": "c:d:2", "create": "c.D"}),
    ("argument-survives-the-shell", lambda _t: argument([dict(CONSCRYPT, alias="Outer$Inner")]),
     (["-e", "bundledProviders"], {"bundledProviders": [dict(CONSCRYPT, alias="Outer$Inner")]})),
    ("effective-records-the-build", lambda t: checked(t, [CONSCRYPT]), None),
    ("effective-mismatch", lambda t: checked(t, []), (bundled.BundledError, "bundled_mismatch")),
]


@pytest.mark.parametrize("call, expected", [pytest.param(*row[1:], id=row[0]) for row in ROWS])
def test_bundled(tmp_path, call, expected):
    if isinstance(expected, tuple) and isinstance(expected[0], type):
        with pytest.raises(expected[0], match=expected[1]):
            call(tmp_path)
    else:
        assert call(tmp_path) == expected
