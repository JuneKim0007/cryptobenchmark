"""<folder>/.lock, or a phone's or the host's lock file: one run on a results root, device folder, phone or host at a time; the process
holding it may take it again without blocking; holder() asks without taking it. fcntl.flock is POSIX only."""
from __future__ import annotations

import fcntl
import os
from pathlib import Path

from cryptobench.shared.errors.input_error import InputError
from cryptobench.shared.paths import RunTree

# flock conflicts between two descriptors of one process too, so the guide and its probe_device share one
_HELD: dict[Path, list] = {}


class DeviceLock:

    def __init__(self, key: Path):
        self.key, self.held = key, True

    @classmethod
    def take(cls, folder: Path) -> DeviceLock:
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        return cls.take_key(RunTree(folder.resolve()).lock, str(folder))

    @classmethod
    def take_key(cls, lock: Path, what: str) -> DeviceLock:
        """device_busy when another process holds it; the descriptor is not inherited by children (O_CLOEXEC)."""
        lock.parent.mkdir(parents=True, exist_ok=True)
        key = lock.resolve()
        if key in _HELD:
            _HELD[key][1] += 1
            return cls(key)
        fd = os.open(key, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            owner = _owner(fd)
            os.close(fd)
            raise InputError(f"device_busy: {what} is in use by another run (pid {owner}); wait for it to end") from None
        os.ftruncate(fd, 0)
        os.write(fd, str(os.getpid()).encode())
        _HELD[key] = [fd, 1]
        return cls(key)

    @staticmethod
    def holder(lock: Path) -> str | None:
        """The pid of another process holding lock, else None; a missing file or a dead pid is free without any flock, so a run starting
        then is never refused."""
        try:
            fd = os.open(lock, os.O_RDONLY)
        except FileNotFoundError:
            return None
        try:
            owner = _owner(fd)
            if lock.resolve() in _HELD or not _alive(owner):
                return None
            try:
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return owner
            return None
        finally:
            os.close(fd)

    def release(self) -> None:
        if not self.held:
            return
        self.held = False
        held = _HELD[self.key]
        held[1] -= 1
        if not held[1]:
            del _HELD[self.key]
            os.close(held[0])

    def __enter__(self) -> DeviceLock:
        return self

    def __exit__(self, *_) -> None:
        self.release()


def _owner(fd: int) -> str:
    return os.pread(fd, 32, 0).decode(errors="replace").strip() or "unknown"


def _alive(owner: str) -> bool:
    if not owner.isdigit():
        return owner == "unknown"
    try:
        os.kill(int(owner), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True
