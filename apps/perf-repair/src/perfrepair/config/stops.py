"""The one reader of `stops.<code>`: each read from the run's settings when its
code fires, through the row's resolver (unset: the default; bad: one warning, then the default); a fixed code set is
one warning, ignored."""
from __future__ import annotations


from ..inputs.table import STOP_ROWS
from cryptobench.shared.errors import policy
from cryptobench.shared.errors.glossary import Code
from . import current
from .load import Loaded
from cryptobench.shared.log.crypto_log import process_log
from cryptobench.shared.log.levels import CRYPTO_WARN



def read_stop(code: Code) -> str | None:
    loaded = current.settings()
    if loaded is None:
        return None
    if code.fixed:
        _fixed(loaded, code)
        return None
    return loaded.read(STOP_ROWS[code.code])


def _fixed(loaded: Loaded, code: Code) -> None:
    key = f"stops.{code.code}"
    value = loaded.settings.get(key)
    # remembered beside the values it chose, so one load warns once
    if value is None or (key, "fixed") in loaded.chosen:
        return
    loaded.chosen[key, "fixed"] = value
    process_log.crypto_log(CRYPTO_WARN, "stop_fixed", f"{key} {value}, {code.code} is fixed ({code.why}); ignored (file {loaded.file})",
                           data={"input": key, "source": f"file {loaded.file}"})


def install_stops(loaded: Loaded) -> None:
    """The run's settings, and this module as the stops reader terminate asks."""
    current.install(loaded)
    policy.install(read_stop)
