"""A lock another run holds or asks for: a child process takes the host's ("host"), a phone's (a serial) or a results folder's (a Path)
lock; held_lock keeps it until the block ends, refused_by lets it go at once."""
import os
import pathlib
import subprocess
import sys
from contextlib import contextmanager

from cryptobench.shared import paths

HOLD = ("import sys; from cryptobench.shared import paths; from cryptobench.shared.results.lock import DeviceLock; kind, key = sys.argv[1:]; "
        "DeviceLock.take(key) if kind == 'folder' else DeviceLock.take_key(paths.host_lock() if kind == 'host' else paths.phone_lock(key), key); "
        "print('held', flush=True); sys.stdin.read()")


def _child(key):
    kind = "folder" if isinstance(key, os.PathLike) else "host" if key == "host" else "phone"
    library = pathlib.Path(paths.__file__).parents[3]
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(library), os.environ.get("PYTHONPATH", "")])}
    return [sys.executable, "-c", HOLD, kind, str(key)], env


@contextmanager
def held_lock(key):
    """Yields the holder's pid once it holds the lock."""
    argv, env = _child(key)
    holder = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
    try:
        assert holder.stdout.readline().strip() == "held"
        yield holder.pid
    finally:
        holder.stdin.close()
        holder.wait(10)


def refused_by(key):
    """(exit, stderr) of another process taking the lock and letting it go: 0 and "" when it was free."""
    argv, env = _child(key)
    child = subprocess.run(argv, input="", capture_output=True, text=True, env=env, timeout=10)
    return child.returncode, child.stderr
