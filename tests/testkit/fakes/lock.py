"""A lock another run holds: a child process takes the host's ("host"), a phone's (a serial) or a results folder's (a Path) lock and keeps it
until the block ends."""
import os
import pathlib
import subprocess
import sys
from contextlib import contextmanager

from cryptobench.shared import paths

HOLD = ("import sys; from cryptobench.shared import paths; from cryptobench.shared.results.lock import DeviceLock; kind, key = sys.argv[1:]; "
        "DeviceLock.take(key) if kind == 'folder' else DeviceLock.take_key(paths.host_lock() if kind == 'host' else paths.phone_lock(key), key); "
        "print('held', flush=True); sys.stdin.read()")


@contextmanager
def held_lock(key):
    """Yields the holder's pid once it holds the lock."""
    kind = "folder" if isinstance(key, os.PathLike) else "host" if key == "host" else "phone"
    library = pathlib.Path(paths.__file__).parents[3]
    holder = subprocess.Popen([sys.executable, "-c", HOLD, kind, str(key)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                              env={**os.environ, "PYTHONPATH": os.pathsep.join([str(library), os.environ.get("PYTHONPATH", "")])})
    try:
        assert holder.stdout.readline().strip() == "held"
        yield holder.pid
    finally:
        holder.stdin.close()
        holder.wait(10)
