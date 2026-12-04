"""entry_check over every entry of a catalogue, for the tests that hold the packaged or a mutated catalogue to it."""
from cryptobench.shared.catalogue.algorithms import Algorithms
from cryptobench.shared.catalogue.families import Families
from cryptobench.shared.catalogue.names import Names
from perfrepair.validation.catalogue_entry import entry_check


def catalogue_problems(catalogue: Algorithms) -> list[str]:
    """Every entry's problems, each as `<family> <id>: <problem>`."""
    families, names = Families.load(), Names.load()
    return [f"{e.family} {e.id}: {p}" for e in catalogue.entries for p in entry_check(e, catalogue, families, names)]
