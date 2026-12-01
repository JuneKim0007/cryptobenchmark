"""The capture, trial and requirements a discovery wrote, known by path and paired by stamp; never the newest in a kept folder; Discovered,
the files of one published discovery."""
import pathlib
import re
from dataclasses import dataclass

from cryptobench.shared import paths
from cryptobench.shared.errors.failures import CommandError

CAPTURE = re.compile(r"probe_(\d{8}T\d{6}Z)\.yaml")


def _stamp(capture):
    return CAPTURE.fullmatch(capture.name).group(1)


def stamped(directory):
    return {path.name for path in paths.Discovery(directory).captures() if CAPTURE.fullmatch(path.name)}


def pair(capture):
    """The trial written with this capture: the same stamp, never another trial in the folder."""
    trial = paths.Discovery(capture.parent).trial(_stamp(capture))
    if not trial.is_file():
        raise CommandError(f"missing_file: {trial} (the trial of {capture.name})")
    return capture, trial


def requirements(capture):
    """The requirements written with this capture; absent only in a folder a test wrote."""
    return paths.Discovery(capture.parent).requirements(_stamp(capture))


def added_one(directory, before):
    """The one capture added to directory beside those already there, or None unless exactly one was."""
    new = sorted(stamped(directory) - before)
    return directory / new[0] if len(new) == 1 else None


def added(directory, before):
    """The one capture a device probe added to directory beside those already there."""
    capture = added_one(directory, before)
    if capture is None:
        new = sorted(stamped(directory) - before)
        raise CommandError(f"missing_file: {directory}/probe_<stamp>.yaml (the probe added {len(new)} captures, expected 1: {new})")
    return pair(capture)


def printed(lines, directory):
    """The capture ProbeKt names on stdout, written or reused."""
    names = [line for line in lines if CAPTURE.fullmatch(line.rsplit("/", 1)[-1])]
    if len(names) != 1:
        raise CommandError(f"missing_file: {directory}/probe_<stamp>.yaml (ProbeKt named {len(names)} captures)")
    return pair(directory / names[0].rsplit("/", 1)[-1])


@dataclass(frozen=True)
class Discovered:
    """A run's discovery folder, its effective.yaml, capture and trial, and the manifest's files of them (callers add to files)."""
    discovery: pathlib.Path
    effective: pathlib.Path
    capture: pathlib.Path
    trial: pathlib.Path | None
    files: dict


def located(results, capture_name):
    """By the name discover_in_place() returned: after a publish into a kept discovery/ the folder holds older captures too."""
    discovery, configured = paths.RunTree(results).discovery.root, paths.RunTree(results).configuration.root
    capture, trial = pair(discovery / capture_name)
    effective = paths.Configuration(configured).effective
    files = {key: path for key, path in (("probe", capture), ("trial", trial), ("requirements", requirements(capture)),
                                         ("unidentified", paths.Discovery(discovery).unidentified), ("inventory", paths.Configuration(configured).inventory),
                                         ("effective", effective), ("report", paths.Configuration(configured).report)) if path and path.is_file()}
    return Discovered(discovery, effective, capture, trial, files)
