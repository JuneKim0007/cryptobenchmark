"""Imported by every Python child a test starts (the plugin puts this folder first on PYTHONPATH): starting Gradle is refused."""
import subprocess

_real = subprocess.Popen.__init__


def _guarded(self, args, *rest, **options):
    words = [str(w) for w in (args if isinstance(args, (list, tuple)) else [args])]
    if any(w.endswith("gradlew") or w.endswith("/gradle") for w in words):
        raise RuntimeError(f"nogradle: a test child started Gradle: {' '.join(words)[:200]}")
    return _real(self, args, *rest, **options)


subprocess.Popen.__init__ = _guarded
