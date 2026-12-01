"""The glossary closes over the packaged catalogues, recipes.yaml, deviations.yaml and groups.yaml: every word in them is defined, each
spelled one way, every term used or justified; what_is answers a definition or a coded refusal."""
from collections import defaultdict

import pytest
import yaml

from cryptobench.shared.catalogue.algorithms import COMMON, DIRECTORY, SUFFIX, algorithms
from cryptobench.shared.catalogue.families import Families
from cryptobench.shared.catalogue.glossary import (ALL, DERIVED, GlossaryError, _override, deviation_problems, direction_problems, MEANS, UNUSED, VALUES,
                                                   entry_terms, provider_key_problems, recipe_problems, recipe_terms, role_problems, roles, term_problems,
                                                   tree, what_is)
from cryptobench.shared.catalogue.recipes import CATALOG as RECIPES, recipes
from cryptobench.shared.catalogue.groups import CATALOG as GROUPS
from cryptobench.shared.catalogue.names import CATALOG as NAMES_FILE, Names, fold
from cryptobench.shared.catalogue.deviations import CATALOG as DEVIATIONS
from cryptobench.shared.catalogue.provider_builds import CATALOG as PROVIDER_BUILDS


def _catalogues():
    return {p.name[:-len(SUFFIX)]: yaml.safe_load(p.read_text()) for p in sorted(DIRECTORY.glob("*" + SUFFIX))}


def _terms():
    """Every term of the tree as (path, node)."""
    out = []
    def walk(node, path):
        if isinstance(node, dict) and MEANS in node:
            out.append((path, node))
        if isinstance(node, dict):
            for k, v in node.items():
                if isinstance(v, dict) and k not in (VALUES, UNUSED):
                    walk(v, f"{path}.{k}" if path else str(k))
    walk({k: v for k, v in tree().items() if k != "schemaVersion"}, "")
    return out


def _recipes() -> dict:
    return yaml.safe_load(RECIPES.read_text())


def differs(found, expected):
    return [] if found == expected else [(found, expected)]


def spelled_twice():
    seen = defaultdict(lambda: defaultdict(set))
    for doc in _catalogues().values():
        for raw in doc["algorithms"].values():
            for path, value in entry_terms(raw):
                if isinstance(value, str):
                    seen[path][fold(value)].add(value)
    return sorted((p, tuple(sorted(s))) for p, v in seen.items() for s in v.values() if len(s) > 1)


def unsourced_or_none():
    return [ident for doc in _catalogues().values() for ident, raw in doc["algorithms"].items()
            if "unsourced" in str(raw) or [r for r in raw["required"] if r.get("value") == "none"]]


def groups_off_glossary():
    doc, words = _groups(), what_is("group")
    off = sorted(set(doc) - set(words))
    for group, raw in doc["groups"].items():
        assert what_is("group.family", group)
        off += sorted(set(raw) - {"algorithms", "exemplars"})
        for i in [*raw.get("algorithms", []), *raw["exemplars"]]:
            assert what_is("group.algorithms", i)
    return off


def exemplars_outside():
    from cryptobench.shared.catalogue.groups import group_catalog
    families = Families.load()
    return [(g.family, e) for g in group_catalog().families for e in g.exemplars
            if e not in {f"{families.by_id[g.family].type}|{n}" for n in g.algorithms}]


def common_off_glossary():
    common = yaml.safe_load(COMMON.read_text())
    off = sorted(set(common) - {*what_is("algorithm.common"), "schemaVersion"})
    for name, row in common["keyStrength"].items():
        assert what_is("algorithm.sourcedOnly.value.key", name)
        off += sorted(set(row) - {"source", "bits"})
    return off


def recipes_unnamed():
    rows = [r for e in algorithms().entries for r in [*e.raw["required"], *(v for o in e.raw["providers"].values() for v in o.values())]]
    named = {r["recipe"] for r in rows if isinstance(r, dict) and "recipe" in r}
    nested = {a["recipe"] for r in recipes().by_id.values() for a in r.get("args") or [] if a.get("kind") == "recipe"}
    return differs(set(recipes().by_id), named | nested)


# id, the check over the packaged files: what it finds wrong
CLOSURE = [
    ("catalogue-terms", lambda: sorted({p for doc in _catalogues().values() for raw in doc["algorithms"].values()
                                        for p in term_problems(raw) + provider_key_problems(raw)})),
    ("one-spelling-per-path", spelled_twice),
    ("no-unsourced-or-none", unsourced_or_none),
    ("recipes-words-and-roles", lambda: recipe_problems(_recipes()) + role_problems()),
    ("deviations-words", lambda: deviation_problems(yaml.safe_load(DEVIATIONS.read_text()))),
    ("every-term-used", lambda: unused_terms()),
    ("family-words-are-families", lambda: differs(what_is("group.family")["values"],
                                                  {f.id: f.description for f in [*Families.load().all, Families.load().unidentified]})),
    ("every-family-word", lambda: differs(set(what_is("group.family")["values"]), {f.id for f in Families.load().all} | {"unidentified"})),
    ("groups-words-and-ids", groups_off_glossary),
    ("exemplars-are-members", exemplars_outside),
    ("common-in-glossary", common_off_glossary),
    ("roles-go-to-real-types", lambda: sorted({e for r in roles().values() for e in r.get("goesTo", {})} - Families.load().types)),
    ("every-recipe-named", recipes_unnamed),
    ("lives-and-directions", lambda: direction_problems() + differs(
        set(tree()["algorithm"]["operations"]["value"]["directions"]), set(tree()["algorithm"]["operations"]["value"]["values"]))),
]


@pytest.mark.parametrize("check", [pytest.param(check, id=name) for name, check in CLOSURE])
def test_packaged_catalogue_has_no_problems(check):
    assert check() == []


def refuses(match):
    return GlossaryError, match


# id, path, value, what the definition starts with or holds, or refuses(pattern)
WHAT_IS = [
    ("peer-public-key", "algorithm.required.name", "peerPublicKey", "The other party's public key"),
    ("required-subtree", "algorithm.required", ALL, {"name", "passedTo", "recipe", "bytes", "sameGroupAs"}),
    ("group-section", "group", ALL, {"family", "description", "exemplars", "algorithms", "members", "unidentified"}),
    ("authenticated-true", "algorithm.conditions.authenticated.value", True, "Decrypt or verify fails"),
    ("unknown-key", "algorithm.nope", ALL, refuses("glossary_unknown: .*valid here")),
    ("unknown-value", "algorithm.required.name", "nope", refuses("glossary_unknown: .*peerPublicKey")),
    ("section-has-no-value", "algorithm.required", "x", refuses("glossary_unknown: .*is a section")),
    ("no-term", "algorithm.sourcedOnly.url", "x", refuses("glossary_unknown: .*no term")),
    ("not-a-number", "algorithm.conditions.output.bytes", "x", refuses("glossary_unknown: .*no number")),
    *((f"closed-boolean-{path.split('.')[-2]}-{value}", path, value, refuses("no value"))
      for path, value in [("algorithm.contract.input.passwordBased", 1), ("algorithm.conditions.authenticated.value", 0),
                          ("algorithm.conditions.wrapOnly.value", 1), ("algorithm.contract.input.wrap", 0)]),
    *((f"formula-{value}", "algorithm.conditions.output.formula", value, "Result length from input length")
      for value in ("same", "any", "pad:16", "plus:8", "fixed:256")),
    *((f"formula-{value}", "algorithm.conditions.output.formula", value, refuses(None)) for value in ("anyX", "pad:", "pad:0", "fixed:256X")),
]


@pytest.mark.parametrize("path, value, expected", [pytest.param(*row[1:], id=row[0]) for row in WHAT_IS])
def test_what_is(path, value, expected):
    if isinstance(expected, tuple):
        with pytest.raises(expected[0], match=expected[1]):
            what_is(path, value)
    elif isinstance(expected, set):
        assert set(what_is(path, value)) >= expected
    else:
        assert what_is(path, value).startswith(expected)


def test_a_derived_term_is_refused_when_stored():
    assert any("derived" in p for p in term_problems({"lifecycle": {"reinit": {"value": "perUse", "source": "inferred"}}}))


def test_a_new_entry_with_an_unlisted_term_is_refused_naming_the_term():
    from cryptobench.shared.catalogue.algorithms import Entry
    from perfrepair.validation.catalogue_entry import entry_check
    catalogue, families = algorithms(), Families.load()
    entry = catalogue.of("digest.none", "MessageDigest|MD5")
    assert entry_check(entry, catalogue, families, Names.load()) == []
    bad = Entry(entry.id, entry.family, {**entry.raw, "required": [{"name": "colour", "source": "inferred"}]})
    swapped = type(catalogue)(tuple(bad if e.id == entry.id else e for e in catalogue.entries), catalogue.common)
    assert any("algorithm.required.name: no value 'colour'" in p for p in entry_check(bad, swapped, families, Names.load()))


def unused_terms():
    used = defaultdict(set)
    for doc in _catalogues().values():
        for raw in doc["algorithms"].values():
            for path, value in entry_terms(raw):
                used[path].update(value if isinstance(value, list) else [value])
    for path, value in recipe_terms(_recipes()):
        used[path].add(value)
    for path, values in _group_words().items():
        used[path].update(values)
    named = used["algorithm.required.name"] | used["algorithm.optional.name"] | used["recipe.args.role"]
    for name, role in roles().items():
        used[f"algorithm.role.{name}"].add(None) if name in named else None
        used["algorithm.make"].add(role["make"])
        used["algorithm.lives"].update(role["lives"].values() if isinstance(role["lives"], dict) else [role["lives"]])
    builds, names = yaml.safe_load(PROVIDER_BUILDS.read_text()), yaml.safe_load(NAMES_FILE.read_text())
    used.update({f"build.{k}": {None} for k in [*builds, "name", "selfReported", "providers.behaviour", "providers.registers", "providers.registers.builds", "providers.registers.names"]})
    held = [row["behaviour"] for row in builds["providers"].values()]
    deviations = yaml.safe_load(DEVIATIONS.read_text())
    used.update({f"deviation.{k}": {None} for k in [*deviations, "id", "fact", "builds", "names", "set"]})
    held += [row["set"] for row in deviations["deviations"].values()]
    for path, value in (pair for one in held for at, v in one.items() for pair in _override(at, v)):
        used[path].update(value if isinstance(value, list) else [value])
    used["build.origin"].update(row["origin"] for row in builds["builds"].values())
    used.update({f"names.{k}": {None} for k in names})
    used["names.engine"].update(names["spellings"])
    used.update({f"names.sized.{k}": {None} for k in ("name", "keySize")})
    used.update({f"names.transformations.{k}": {None} for k in names["transformations"]["Cipher"]})
    used["algorithm.direction"].update(tree()["algorithm"]["operations"]["value"]["directions"].values())
    # plan: the build plans of the next step use it
    outside = ("algorithm.schemaVersion", "algorithm.family", "algorithm.id", "algorithm.common.", "plan.")
    unused = []
    for path, node in _terms():
        if path.startswith(outside) or node.get(DERIVED):
            continue
        justified = node.get(UNUSED) or {}
        if path not in used and not isinstance(justified, str):
            unused.append(path)
        unused += [f"{path} {v}" for v in node.get(VALUES) or {} if v not in used[path] and v not in justified]
    return unused


def _groups() -> dict:
    return yaml.safe_load(GROUPS.read_text())


def _group_words() -> dict:
    """Each group.* word groups.yaml holds, and each the read tools return about a group."""
    from cryptobench.shared.catalogue.views import get_group, list_groups
    doc, words = _groups(), defaultdict(set)
    for key in doc:
        words[f"group.{key}"].add(None)
    for group, raw in doc["groups"].items():
        words["group.family"].add(group)
        words[f"group.{group}"].add(None)
        for key in raw:
            words[f"group.{key}"].add(None)
    returned = {k for g in list_groups() for k in g} | set(get_group(next(iter(doc["groups"]))))
    for key in returned:
        words[f"group.{key}"].add(None)
    return words
