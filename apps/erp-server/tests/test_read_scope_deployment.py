import json

import pytest
from django.core.checks import run_checks
from django.core.management import call_command
from django.core.management.base import CommandError

SCOPE = "erp_server.middleware.ReadRequestScopeMiddleware"
AUTH = "django.contrib.auth.middleware.AuthenticationMiddleware"
OBSERVATION = "erp_server.query_observation.QueryObservationMiddleware"


def deployment_errors(settings, middleware, *, observe=False):
    settings.MIDDLEWARE = middleware
    settings.QUERY_OBSERVATION_ENABLED = observe
    return {issue.id for issue in run_checks(include_deployment_checks=True, tags=["mmos_runtime"])}


@pytest.mark.parametrize("chain", [[AUTH], [SCOPE, AUTH], [AUTH, SCOPE, SCOPE]])
def test_deploy_check_detects_stale_read_scope_configuration(settings, chain):
    assert deployment_errors(settings, chain) == {"iam.E001"}


def test_deploy_check_accepts_effective_settings_and_observation_opt_in(settings):
    assert deployment_errors(settings, [AUTH, SCOPE]) == set()
    assert deployment_errors(settings, [AUTH, SCOPE], observe=True) == {"iam.E002"}
    assert deployment_errors(settings, [OBSERVATION, AUTH, SCOPE], observe=True) == set()


def test_prepare_runtime_config_preserves_values_and_source(tmp_path, settings):
    source = tmp_path / "source.json"
    output = tmp_path / "staged.json"
    expected = {"MIDDLEWARE": [AUTH, "custom.Other"], "CUSTOM": {"value": "业务参数"}}
    source.write_text(json.dumps(expected), encoding="utf-8")
    call_command("prepare_read_scope_config", str(source), str(output))
    assert json.loads(source.read_text(encoding="utf-8")) == expected
    assert json.loads(output.read_text(encoding="utf-8")) == {
        **expected,
        "MIDDLEWARE": [AUTH, "custom.Other", SCOPE],
    }
    assert (
        deployment_errors(settings, json.loads(output.read_text(encoding="utf-8"))["MIDDLEWARE"])
        == set()
    )
    again = tmp_path / "again.json"
    call_command("prepare_read_scope_config", str(output), str(again))
    assert json.loads(again.read_text(encoding="utf-8")) == json.loads(
        output.read_text(encoding="utf-8")
    )
    with pytest.raises(CommandError):
        call_command("prepare_read_scope_config", str(source), str(source))
    assert json.loads(source.read_text(encoding="utf-8")) == expected


@pytest.mark.parametrize("invalid", [{}, {"MIDDLEWARE": "bad"}, {"MIDDLEWARE": ["custom.Other"]}])
def test_prepare_rejects_unknown_middleware_config(tmp_path, invalid):
    source, output = tmp_path / "source.json", tmp_path / "staged.json"
    source.write_text(json.dumps(invalid), encoding="utf-8")
    with pytest.raises(CommandError):
        call_command("prepare_read_scope_config", str(source), str(output))
    assert not output.exists()
