"""What a flow table's steps share: a kept read and a stored document changed in place."""
from dataclasses import dataclass

from cryptobench.shared.document.document import read_yaml
from testkit.files import yaml_file


@dataclass(frozen=True)
class Keep:
    """A flow step that keeps what read(subject) gives under name, for the row's read."""
    name: str
    read: object


def edit_yaml(path, change):
    """path's document changed in place by change(doc)."""
    doc = read_yaml(path)
    change(doc)
    yaml_file(path, doc)
