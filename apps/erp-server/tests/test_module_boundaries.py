from django.apps import apps

EXPECTED_ERP_MODULES = {
    "annotation",
    "approval",
    "assistant",
    "audit",
    "hr",
    "iam",
    "integration",
    "organization",
    "payroll",
}

REMOVED_SCOPE_MODULES = {
    "masterdata",
    "project",
    "recruitment",
    "settlement",
    "time_tracking",
    "workforce",
}


def test_runtime_module_scope_is_intentionally_small() -> None:
    installed_modules = {
        config.label for config in apps.get_app_configs() if config.name.startswith("modules.")
    }

    assert installed_modules == EXPECTED_ERP_MODULES
    assert installed_modules.isdisjoint(REMOVED_SCOPE_MODULES)
