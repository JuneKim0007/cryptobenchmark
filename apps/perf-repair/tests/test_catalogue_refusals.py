"""A packaged catalogue file changed one way is refused at load with its code: a catalogue, deviations.yaml, recipes.yaml,
provider-builds.yaml or the name index, each through its own loader."""
import shutil

import pytest
import yaml

from cryptobench.shared.catalogue import provider_builds, recipes
from cryptobench.shared.catalogue.algorithms import DIRECTORY, AlgorithmsError, load
from cryptobench.shared.catalogue.deviations import DeviationError
from cryptobench.shared.catalogue.names import Names, NamesError
from cryptobench.shared.catalogue.provider_builds import ProviderBuildError
from cryptobench.shared.catalogue.recipes import RecipeError
from testkit.files import yaml_file

GCM, CBC = "Cipher|AES/GCM/NoPadding", "Cipher|AES/CBC/PKCS5Padding"
SECRET = "cipher.secret_catalogue.yaml"
# a file read on its own; every other file is read with the whole catalogue folder
LOADERS = {"recipes.yaml": recipes.load, "provider-builds.yaml": provider_builds.load, "name-index.yaml": Names.load}


def entry(identifier, **fields):
    return lambda d: d["algorithms"][identifier].update(fields)


def row(identifier, added):
    return lambda d: d["algorithms"][identifier]["required"].append(added)


def deviation(**fields):
    return lambda d: d["deviations"].update({"a.one": {"fact": "words", "builds": ["BC @ jdk-25"], "names": ["Cipher|AES"], "set": {"key.type": "AES"},
                                                        **fields}})


def recipe(raw):
    return lambda d: d["recipes"].update({"x.bad": raw})


# id, file, the change, the error, a pattern its message matches
ROWS = [
    ("key-outside-build-list", SECRET, entry(GCM, providers={"BC 1.81": {"optional.tagBits.accepted": [128]}}), AlgorithmsError, "no build of provider-builds.yaml"),
    ("override-names-no-field", SECRET, entry(GCM, providers={"BC": {"optional.nonesuch.accepted": [1]}}), AlgorithmsError, "names no field"),
    ("row-unknown-recipe", SECRET, row(CBC, {"name": "iv", "recipe": "jca.nope", "passedTo": "init", "source": "inferred"}), AlgorithmsError, "is no recipe"),
    ("row-recipe-without-role", SECRET, row(CBC, {"name": "salt", "recipe": "jca.ivSpec", "passedTo": "init", "source": "inferred"}), AlgorithmsError,
     "passes no such role"),
    ("recipe-no-form", "recipes.yaml", recipe({"class": "a.b.C", "builder": "x"}), RecipeError, "recipes_invalid: .*none of the forms"),
    ("recipe-nested-missing", "recipes.yaml", recipe({"class": "a.b.C", "args": [{"kind": "recipe", "recipe": "jca.nope"}]}), RecipeError, "recipes_invalid: .*no recipe"),
    ("recipe-constant-with-role", "recipes.yaml", recipe({"class": "a.b.C", "args": [{"kind": "constant", "role": "iv", "value": 1}]}), RecipeError,
     "recipes_invalid: .*holds a value and no role"),
    ("recipe-arg-without-role", "recipes.yaml", recipe({"class": "a.b.C", "args": [{"kind": "bytes"}]}), RecipeError, "recipes_invalid: .*names its role"),
    ("deviations-two-state-one-path", "deviations.yaml", lambda d: (deviation()(d), d["deviations"].update({"a.two": d["deviations"]["a.one"]})),
     AlgorithmsError, "both state key.type"),
    ("deviation-name-in-no-catalogue", "deviations.yaml", deviation(names=["Cipher|NO-SUCH"]), AlgorithmsError, "no entry of the catalogues"),
    ("deviations-unknown-key", "deviations.yaml", lambda d: d.update(colour="red"), DeviationError, "no term deviation.colour"),
    ("deviation-unknown-field", "deviations.yaml", deviation(colour="red"), DeviationError, "no term deviation.colour"),
    ("deviation-id-not-an-id", "deviations.yaml", lambda d: (deviation()(d), d["deviations"].update({"not an id": d["deviations"].pop("a.one")})),
     DeviationError, "deviation.id"),
    ("deviation-closed-value", "deviations.yaml", deviation(set={"key.origin": "colour"}), DeviationError, "key.origin"),
    ("deviation-unknown-build", "deviations.yaml", deviation(builds=["BC 1.81"]), DeviationError, "BC 1.81"),
    ("builds-unknown-key", "provider-builds.yaml", lambda d: d.update(colour=1), ProviderBuildError, "build.colour"),
    ("build-unknown-field", "provider-builds.yaml", lambda d: next(iter(d["builds"].values())).update(colour=1), ProviderBuildError, "build.colour"),
    ("build-closed-origin", "provider-builds.yaml", lambda d: next(iter(d["builds"].values())).update(origin="colour"), ProviderBuildError, "no value 'colour'"),
    ("build-key-form", "provider-builds.yaml", lambda d: d["builds"].update({"BC 1.79": {"name": "BC", "selfReported": "1.79", "origin": "host"}}),
     ProviderBuildError, "not <name> @ <build>"),
    ("registers-canonical-id", "provider-builds.yaml", lambda d: d["providers"]["AndroidKeyStore"]["registers"][0]["names"].append("KeyGenerator|HMACSHA256"),
     ProviderBuildError, r"AndroidKeyStore.registers: KeyGenerator\|HMACSHA256 is not a canonical id, the names file gives HmacSHA256"),
    ("names-unknown-key", "name-index.yaml", lambda d: d.update(colour=1), NamesError, "names.colour"),
    ("names-unknown-engine", "name-index.yaml", lambda d: d["spellings"].update(Colour={"A": []}), NamesError, "no value 'Colour'"),
    ("names-sized-field", "name-index.yaml", lambda d: d["sized"]["Cipher"]["AES_128"].update(colour=1), NamesError, "names.sized.colour"),
    ("names-transformations-field", "name-index.yaml", lambda d: d["transformations"]["Cipher"].update(colour=[]), NamesError, "names.transformations.colour"),
]


@pytest.mark.parametrize("name, change, error, match", [pytest.param(*r[1:], id=r[0]) for r in ROWS])
def test_mutated_catalogue_is_refused(tmp_path, name, change, error, match):
    target = tmp_path / "algorithms"
    shutil.copytree(DIRECTORY, target)
    path = target / name
    document = yaml.safe_load(path.read_text())
    change(document)
    yaml_file(path, document)
    with pytest.raises(error, match=match):
        LOADERS[name](path) if name in LOADERS else load(target)
