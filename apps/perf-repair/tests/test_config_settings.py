import logging

import pytest
import yaml

from cryptobench.shared import paths
from perfrepair.config.settings import ConfigError, Settings, parse, unknown_keys
from testkit import repo_files

KEEP = "keep secrets in the environment or .env"


def warnings(caplog):
    return [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]


def parsed(document, caplog):
    """The refusal parse raises (None when it parses) and the warnings it logged."""
    try:
        parse(document, "c.yaml")
    except ConfigError as e:
        return str(e), warnings(caplog)
    return None, warnings(caplog)


def secret(where):
    return f"secret_key: {where}: {KEEP}"


# id, the settings document -> the refusal (None: it parses) and the warning lines
@pytest.mark.parametrize("document, refusal, warned", [
    pytest.param({"agnt": {}}, None,
                 ["unknown_key_ignored: agnt, known ['aiGateway', 'paths', 'device', 'apps', 'timeouts', 'stops'] (c.yaml)"],
                 id="unknown-top-key"),
    pytest.param({"device": {"name": "x"}}, None,
                 ["unknown_key_ignored: device.name, known ['screening', 'grouping', 'benchmark', 'filterByApps', 'bundled', 'id'] "
                  "(c.yaml)"],
                 id="unknown-section-key"),
    pytest.param({"device": {"grouping": {"assign": {"efort": "low"}}}}, None,
                 ["unknown_key_ignored: device.grouping.assign.efort, known ['gateway', 'model', 'effort', 'webSearch', 'budget', "
                  "'spendCap'] (c.yaml)"], id="unknown-deep-key"),
    pytest.param({"paths": 3}, None, ["invalid_ignored: paths 3, a mapping; ignored (c.yaml)"], id="safe-section-not-a-mapping"),
    pytest.param({"paths": {"results": None}}, None, ["unknown_key_ignored: paths.results, known ['prompts'] (c.yaml)"],
                 id="moved-key-left-empty"),
    pytest.param({"aiGateway": "claude"}, "invalid: aiGateway claude, a mapping", [], id="error-section-not-a-mapping"),
    pytest.param({"aiGateway": {"claude": "x"}}, "invalid: aiGateway.claude x, a mapping", [], id="error-subsection-not-a-mapping"),
    pytest.param({"device": {"screening": 3}}, "invalid: device.screening 3, a mapping", [], id="screening-not-a-mapping"),
    pytest.param(["a"], "invalid: <root> ['a'], a mapping", [], id="root-not-a-mapping"),
    pytest.param({"aiGateway": {"apiKey": "x"}}, secret("aiGateway.apiKey"), [], id="secret-api-key"),
    pytest.param({"aiGateway": {"claude": {"apiKey": "x"}}}, secret("aiGateway.claude.apiKey"), [], id="secret-gateway-api-key"),
    pytest.param({"aiGateway": {"someone": {"token": "x"}}}, secret("aiGateway.someone.token"), [], id="secret-under-unknown-gateway"),
    pytest.param({"ANTHROPIC_API_KEY": "x"}, secret("ANTHROPIC_API_KEY"), [], id="secret-env-name"),
    pytest.param({"apps": {"replace": {"auth_token": "x"}}}, secret("apps.replace.auth_token"), [], id="secret-auth-token"),
    pytest.param({"aiGateway": {"claude": {"model": "sk-ant-abc"}}}, secret("aiGateway.claude.model"), [], id="secret-value-model"),
    pytest.param({"aiGateway": {"use": "sk-ant-abc"}}, secret("aiGateway.use"), [], id="secret-value-use"),
    pytest.param({"device": {"grouping": {"assign": {"model": "sk-ant-abc"}}}}, secret("device.grouping.assign.model"), [],
                 id="secret-value-deep"),
    pytest.param({"nowhere": {"deep": [{"password": "x"}]}}, secret("nowhere.deep[0].password"), [], id="secret-in-list-under-unknown"),
    pytest.param({"nowhere": ["sk-ant-abc"]}, secret("nowhere[0]"), [], id="secret-value-in-list"),
    pytest.param({"paths": {"results": "r"}}, "placement: paths.results is no perfrepair.yaml key; set results in the settings index, "
                 "or --results-root", [], id="moved-results"),
    pytest.param({"run": {"id": "one"}}, "placement: run.id is no perfrepair.yaml key; set run.id in the settings index, or guide "
                 "--run-id", [], id="moved-run-id"),
])
def test_parse(document, refusal, warned, caplog):
    assert parsed(document, caplog) == (refusal, warned)


def test_empty_file_and_null_values_are_unset():
    assert parse(None, "c.yaml") == Settings()
    assert parse({"aiGateway": None, "device": {"grouping": None}}, "c.yaml").get("device.grouping.limit") is None


def test_a_safe_section_not_a_mapping_sets_nothing():
    assert parse({"paths": 3}, "c.yaml").get("paths.prompts") is None


def test_unknown_keys_lists_what_parse_warns_about():
    assert unknown_keys({"agnt": 1, "apps": {"names": []}, "device": {"grouping": {"assign": {"efort": "low"}}}}) == [
        "agnt", "apps.names", "device.grouping.assign.efort"]


def test_the_example_file_parses_without_a_warning(caplog):
    example = repo_files.PERFREPAIR_EXAMPLE
    parse(yaml.safe_load(example.read_text()), str(example))
    assert warnings(caplog) == []
