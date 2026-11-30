"""A flow step that measures with the packaged interchange rules and group catalog, under a fixture that replaced them."""
from cryptobench.shared.catalogue import groups as group_catalog_file
from perfrepair.catalog import signature

INTERCHANGE, LOAD = signature.interchange, group_catalog_file.load


def real_catalog(flow):
    """Set back through the flow's monkeypatch, so its teardown still ends on these same originals."""
    flow.monkeypatch.setattr(signature, "interchange", INTERCHANGE)
    flow.monkeypatch.setattr(group_catalog_file, "load", LOAD)
    group_catalog_file.group_catalog.cache_clear()
