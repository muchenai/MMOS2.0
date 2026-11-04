from importlib.util import find_spec


def test_durable_project_incentive_models_are_registered():
    from django.apps import apps

    assert apps.all_models["integration"].get("projectincentivesource") is not None
    assert apps.all_models["integration"].get("projectincentivejob") is not None
    assert apps.all_models["integration"].get("projectincentiveattachment") is not None


def test_dedicated_project_incentive_runtime_exists():
    assert find_spec("modules.integration.use_cases.project_incentive_jobs") is not None
    assert find_spec("modules.integration.feishu.project_incentive_websocket") is not None


def test_project_incentive_schedule_is_disabled_by_default(settings):
    assert getattr(settings, "PROJECT_INCENTIVE_SYNC_ENABLED", None) is False


def test_project_incentive_api_is_mounted():
    from modules.integration.api import router

    assert any("project-incentives" in prefix for prefix, *_ in router._routers)


def test_configuration_guard_respects_shared_explicit_deny(monkeypatch):
    from types import SimpleNamespace

    import pytest
    from django.core.exceptions import PermissionDenied

    from modules.iam import services as iam
    from modules.integration.use_cases import project_incentive_configuration as config

    actor = SimpleNamespace(pk=1, has_perm=lambda code: True)
    query = SimpleNamespace(filter=lambda **kwargs: SimpleNamespace(first=lambda: actor))
    monkeypatch.setattr(config, "get_user_model", lambda: SimpleNamespace(objects=query))
    monkeypatch.setattr(iam, "business_permissions_enabled", lambda: False)
    monkeypatch.setattr(iam, "project_permission_scope", lambda actor, code: "none")
    with pytest.raises(PermissionDenied):
        config.require_actor(actor)
