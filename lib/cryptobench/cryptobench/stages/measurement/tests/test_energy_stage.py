"""effective.yaml's energy entries: the captures a run measures and its one source, or the refusal."""
import pytest

from cryptobench.shared.document.document import read_yaml
from cryptobench.shared.errors.failures import CommandError, EnergyError
from cryptobench.shared.settings.effective_view import EnergyView
from cryptobench.stages.measurement.energy import steps as energy_stage


def view(tmp_path, text):
    (tmp_path / "effective.yaml").write_text(text)
    return EnergyView(read_yaml(tmp_path / "effective.yaml"))


@pytest.mark.parametrize("text, captures", [
    ("run: {harness: {energy: {capture: dry}}}\nproviders: {p: {t: {a: {}, b: [{harness: {energy: {capture: measured}}}]}}}\n", {"dry", "measured"}),
    ("run: {}\n", {"none"}),
], ids=["entries-inherit-the-run-capture", "no-entries-the-run-capture"])
def test_captures(tmp_path, text, captures):
    assert view(tmp_path, text).captures == captures


def energy(source=None, capture=None):
    fields = ", ".join(f"{k}: {v}" for k, v in (("source", source), ("capture", capture)) if v)
    return f"run: {{harness: {{energy: {{{fields}}}}}}}\n"


@pytest.mark.parametrize("text, adapter", [
    ("run: {}\n", "RailsSource"),
    ("run: {harness: {energy: {source: manafa}}}\nproviders: {p: {t: {a: {}}}}\n", "ManafaSource"),
    (energy("manafa", "dry"), "ManafaSource"),
    (energy("rails", "measured"), "RailsSource"),
    (energy("rails", "dry"), "RailsSource"),
    ("run: {harness: {energy: {source: rails}}}\nproviders: {p: {t: {a: {}, b: {harness: {energy: {source: manafa}}}}}}\n",
     (EnergyError, "energy_sources_differ")),
    (energy("manafa", "measured"), (CommandError, r"^not_supported: energy.source manafa captures measured; it measures dry$")),
    (energy("manafa", "dry") + "providers: {p: {t: {a: {}, b: {harness: {energy: {capture: measured}}}}}}\n",
     (CommandError, "not_supported: energy.source manafa captures measured")),
], ids=["rails-the-default", "manafa-named", "manafa-dry", "rails-measured", "rails-dry", "entries-with-another-source-refused",
        "manafa-refuses-measured", "manafa-refuses-a-measured-entry"])
def test_source(tmp_path, text, adapter):
    if isinstance(adapter, tuple):
        with pytest.raises(adapter[0], match=adapter[1]):
            energy_stage.source(view(tmp_path, text), "py", 120)
        return
    assert type(energy_stage.source(view(tmp_path, text), "py", 120)).__name__ == adapter
