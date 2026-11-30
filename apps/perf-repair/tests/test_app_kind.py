"""app/facts/kind.py: app, library, unknown_layout or not_android from build files and manifests; fixtures in tmp_path."""
import pytest
from perfrepair.app.facts.kind import (
    APP,
    CONVENTION_PLUGIN,
    LEGACY_ANT,
    LIBRARY,
    MANIFEST_ONLY,
    NO_ANDROID_PLUGIN,
    NOT_ANDROID,
    UNKNOWN_LAYOUT,
    android_kind,
)
from testkit.files import tree

CATALOG = """[versions]
agp = "8.5.0"

[plugins]
android-application = { id = "com.android.application", version.ref = "agp" }
android_library = "com.android.library:8.5.0"
kotlin-android = { id = "org.jetbrains.kotlin.android", version = "2.0.0" }
"""


LEGACY = {"AndroidManifest.xml": '<manifest package="legacy.app" >\n</manifest>', "project.properties": "target=android-19\n", "src/x/A.java": "class A {}"}

# id, the tree's files (None: no folder) -> its kind, the reason and the applicationId
KINDS = [
    *((f"the-application-plugin-{n}", {"settings.gradle": "include ':app'\n", f"app/{name}": text}, (APP, None, app_id))
      for n, (name, text, app_id) in enumerate((
          ("build.gradle", "plugins {\n    id 'com.android.application'\n}\nandroid { defaultConfig { applicationId 'x.groovy' } }\n", "x.groovy"),
          ("build.gradle.kts", 'plugins {\n    id("com.android.application")\n}\nandroid { defaultConfig { applicationId = "x.kts" } }\n', "x.kts"),
          ("build.gradle", "apply plugin: 'com.android.application'\nandroid { defaultConfig { applicationId \"x.apply\" } }\n", "x.apply")), 1)),
    ("a-version-catalog-alias-resolves-through-the-plugins-table", {
        "gradle/libs.versions.toml": CATALOG, "app/build.gradle.kts": "plugins {\n    alias(libs.plugins.android.application)\n"
        "    alias(libs.plugins.kotlin.android)\n}\n", "app/src/main/AndroidManifest.xml": '<manifest package="from.manifest" />'},
     (APP, None, "from.manifest")),
    *((f"a-library-form-{n}", files, (LIBRARY, None, None)) for n, files in enumerate((
        {"lib/build.gradle": "plugins { id 'com.android.library' }\n"},
        {"lib/build.gradle.kts": 'plugins { id("com.android.library") }\n'},
        {"lib/build.gradle": "apply plugin: 'com.android.library'\n"},
        {"gradle/libs.versions.toml": CATALOG, "lib/build.gradle.kts": "plugins { alias(libs.plugins.android.library) }\n"}), 1)),
    ("one-application-module-among-libraries-makes-the-tree-an-app", {"lib/build.gradle": "apply plugin: 'com.android.library'\n",
                                                                      "app/build.gradle": "apply plugin: 'com.android.application'\n"},
     (APP, None, None)),
    ("a-commented-out-plugin-is-not-applied", {"build.gradle": "// apply plugin: 'com.android.application'\napply plugin: 'com.android.library'\n"},
     (LIBRARY, None, None)),
    ("a-legacy-ant-app", LEGACY, (APP, LEGACY_ANT, "legacy.app")),
    ("a-legacy-ant-library", {"AndroidManifest.xml": "<manifest/>", "project.properties": "android.library=true\n"}, (LIBRARY, LEGACY_ANT, None)),
    ("a-readme-folder-is-not-android", {"README.md": "x", "main_commit_data.csv": "a,b"}, (NOT_ANDROID, None, None)),
    ("an-absent-folder-is-not-android", None, (NOT_ANDROID, None, None)),
    ("a-lone-manifest-is-an-unknown-layout", {"AndroidManifest.xml": "<manifest/>", "src/x/A.java": "class A {}"},
     (UNKNOWN_LAYOUT, MANIFEST_ONLY, None)),
    ("a-convention-plugin-is-an-unknown-layout", {"app/build.gradle.kts": 'plugins {\n    id("my.android.application")\n}\n',
                                                  "build-logic/src/main/kotlin/A.kt": "class A"}, (UNKNOWN_LAYOUT, CONVENTION_PLUGIN, None)),
    ("gradle-files-without-an-android-plugin-beside-a-manifest", {"build.gradle": "apply plugin: 'android'\n",
                                                                  "src/main/AndroidManifest.xml": "<manifest/>"},
     (UNKNOWN_LAYOUT, NO_ANDROID_PLUGIN, None)),
]


@pytest.mark.parametrize("files, kind", [pytest.param(*row[1:], id=row[0]) for row in KINDS])
def test_kind(tmp_path, files, kind):
    root = tree(tmp_path / "t", files) if files is not None else tmp_path / "absent"
    got = android_kind(root)
    assert (got.kind, got.reason, got.applicationId) == kind
