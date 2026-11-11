import pytest

from modules.integration.use_cases.runtime_status import _consistency


def runtime_row(key, *, state="ready", revision="release-1", config="config-1"):
    return dict(key=key, state=state, revision=revision, config_version=config)


def test_known_config_mismatch_survives_missing_beat():
    verdict, reasons = _consistency(
        [
            runtime_row("web"),
            runtime_row("project_worker", config="config-2"),
            runtime_row("project_beat", state="unavailable", revision=None, config=None),
        ]
    )
    assert verdict == "mismatch"
    assert "config_version_mismatch" in reasons
    assert "project_beat_unavailable" in reasons
    assert "project_beat_metadata_missing" in reasons


@pytest.mark.parametrize("state", ["unavailable", "unknown", "not_integrated"])
def test_untrusted_component_cannot_prove_mismatch(state):
    verdict, reasons = _consistency(
        [
            runtime_row("web"),
            runtime_row("project_worker"),
            runtime_row("project_beat", state=state, revision="release-2", config="config-2"),
        ]
    )
    assert verdict == "unknown"
    assert "revision_mismatch" not in reasons
    assert "config_version_mismatch" not in reasons


@pytest.mark.parametrize("revision", [None, "release-2-dirty"])
def test_known_revision_mismatch_survives_unknown_third_identity(revision):
    verdict, reasons = _consistency(
        [
            runtime_row("web"),
            runtime_row("project_worker", revision="release-2"),
            runtime_row("project_beat", revision=revision),
        ]
    )
    assert verdict == "mismatch"
    assert "revision_mismatch" in reasons


def test_dirty_revision_cannot_prove_config_mismatch():
    verdict, reasons = _consistency(
        [
            runtime_row("web"),
            runtime_row("project_worker"),
            runtime_row("project_beat", revision="release-2-dirty", config="config-2"),
        ]
    )
    assert verdict == "unknown"
    assert "config_version_mismatch" not in reasons


def test_all_ready_clean_members_match():
    assert _consistency(
        [runtime_row(key) for key in ("web", "project_worker", "project_beat")]
    ) == ("match", [])
