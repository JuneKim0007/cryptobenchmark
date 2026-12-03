"""coded_classes(): every class a package's sources declare directly on Coded, imported."""
import ast
import importlib

from cryptobench.shared.errors.coded import Coded


def coded_classes(package):
    """package: its folder, whose name is the import name; a bare or a module-qualified base counts."""
    found = []
    for path in sorted(package.rglob("*.py")):
        parts = path.relative_to(package).with_suffix("").parts
        if "tests" in parts:
            continue
        for node in ast.parse(path.read_text()).body:
            if isinstance(node, ast.ClassDef) and "Coded" in {getattr(base, "id", getattr(base, "attr", "")) for base in node.bases}:
                found.append(getattr(importlib.import_module(".".join((package.name, *parts))), node.name))
    # the scan and the interpreter agree once every module is imported: no subclass the scan missed
    imported = {kind for kind in Coded.__subclasses__() if kind.__module__.split(".")[0] == package.name}
    assert set(found) == imported and found, (found, imported)
    return found
