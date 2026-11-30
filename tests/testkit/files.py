"""Files a test writes: one document by its suffix, or a tree of them."""
import json
from pathlib import Path

import yaml

DUMPS = {".yaml": lambda doc: yaml.safe_dump(doc, sort_keys=False), ".yml": lambda doc: yaml.safe_dump(doc, sort_keys=False),
         ".json": lambda doc: json.dumps(doc, indent=1)}


def yaml_file(path, doc) -> Path:
    """path with its parents made; doc a str is written as is, else dumped by the suffix (.yaml, .yml, .json)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(doc if isinstance(doc, str) else DUMPS[path.suffix](doc))
    return path


def tree(root, spec: dict) -> Path:
    """spec maps a relative path to its content (as yaml_file takes it), or a nested dict to a folder."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    for name, content in spec.items():
        if isinstance(content, dict) and Path(name).suffix not in DUMPS:
            tree(root / name, content)
        else:
            yaml_file(root / name, content)
    return root
