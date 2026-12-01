"""gradle_runner faked by main class: each answer takes the argument string (and, when it names a second parameter, run()'s `failed`)
and returns the printed lines, or raises; no JVM starts."""
import inspect

from cryptobench.shared.device import gradle_runner
from cryptobench.shared.settings import config_check


def fake_gradle(patch, **answers):
    """patch is the test's monkeypatch; returns the (main class, arguments) calls. config_check's per-file cache is cleared."""
    calls = []

    def answer(arguments, main_class, failed=gradle_runner._stop):
        calls.append((main_class, arguments))
        assert main_class in answers, f"{main_class}: no fake answer"
        given = answers[main_class]
        return given(arguments, failed) if len(inspect.signature(given).parameters) > 1 else given(arguments)

    config_check._parsed.cache_clear()
    patch.setattr(gradle_runner, "run", lambda arguments, _stacktrace=False, _stream=False, *, main_class, failed=gradle_runner._stop, **_options:
                  answer(arguments, main_class, failed))
    patch.setattr(gradle_runner, "output_of", answer)
    return calls
