"""演练连接必须拒绝原库作为恢复目标，报告目录必须在忽略目录。"""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/rehearse_customer_sequence_history.py"


def load_script():
    assert SCRIPT.exists(), "缺少受保护的独立恢复演练工具"
    spec = importlib.util.spec_from_file_location("sequence_rehearsal", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    "source,target",
    [
        (
            {"host": "remote", "port": "5432", "dbname": "enterprise_erp"},
            {"host": "127.0.0.1", "port": "55432", "dbname": "mmos_org_rehearsal_test"},
        ),
        (
            {"host": "127.0.0.1", "port": "5432", "dbname": "other_business"},
            {"host": "127.0.0.1", "port": "55432", "dbname": "mmos_org_rehearsal_test"},
        ),
        (
            {"host": "127.0.0.1", "port": "5432", "dbname": "enterprise_erp"},
            {"host": "127.0.0.1", "port": "5432", "dbname": "enterprise_erp"},
        ),
        (
            {"host": "127.0.0.1", "port": "5432", "dbname": "enterprise_erp"},
            {"host": "127.0.0.1", "port": "55432", "dbname": "enterprise_erp"},
        ),
    ],
)
def test_rehearsal_rejects_unsafe_source_or_restore_target(source, target):
    with pytest.raises(ValueError):
        load_script().validate_connections(source, target)


def test_rehearsal_accepts_only_separate_local_instance():
    load_script().validate_connections(
        {"host": "127.0.0.1", "port": "5432", "dbname": "enterprise_erp"},
        {"host": "127.0.0.1", "port": "55432", "dbname": "mmos_org_rehearsal_test"},
    )


def test_equivalent_literal_array_casts_have_same_schema_fingerprint():
    normalize = load_script().canonical_schema_sql
    original = (
        "CHECK ((status)::text = ANY ((ARRAY['A'::character varying, "
        "'B'::character varying])::text[]))"
    )
    restored = (
        "CHECK ((status)::text = ANY (ARRAY[('A'::character varying)::text, "
        "('B'::character varying)::text]))"
    )
    assert normalize(original) == normalize(restored)
    assert normalize(restored.replace("'B'", "'C'")) != normalize(original)
    assert normalize(restored.replace(" = ", " <> ")) != normalize(original)


def test_schema_normalization_preserves_literals_column_casts_and_array_types():
    normalize = load_script().canonical_schema_sql
    assert normalize("CHECK ('(ARRAY[x])::text[]' = note)") != normalize(
        "CHECK ('ARRAY[x]' = note)"
    )
    assert normalize("CHECK (status::text = 'A')") != normalize("CHECK (status = 'A')")
    assert normalize("CHECK (x = ANY ((ARRAY[1])::integer[]))") != normalize(
        "CHECK (x = ANY ((ARRAY[1])::text[]))"
    )


def test_only_one_new_migration_record_may_advance_its_technical_sequence():
    validate = load_script().validate_sequence_change
    before = {"django_migrations_id_seq": [113, True], "person_person_id_seq": [1321, True]}
    validate(before, {**before, "django_migrations_id_seq": [114, True]})
    for after in [
        {**before, "django_migrations_id_seq": [115, True]},
        {**before, "person_person_id_seq": [1322, True]},
        {"django_migrations_id_seq": [114, True]},
    ]:
        with pytest.raises(ValueError):
            validate(before, after)
