"""原库只读快照 → 新建 PG18 容器恢复 → 历史归并目标 → 全表内容指纹校验。

从后端目录通过 uv --env-file 执行。仅允许本机 enterprise_erp 作为来源。
不修改/停写原库，不用 --clean 或 --fake；只清理本次创建的临时容器。
备份含真实人员数据，存放 Git 忽略目录，Windows ACL 限当前用户和 SYSTEM。
"""

import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
SOURCE_CONTAINER = "enterprise-erp-postgres-1"
LABEL = "mmos.sequence-rehearsal"


def historical_rehearsal_commands():
    """仅演练 state-only 历史归并；不附带后来发布的公司字段迁移。"""
    return [
        ("migrate", "annotation", "0046_reconcile_customer_sequence_history", "--noinput"),
        ("check",),
        ("makemigrations", "--check", "--dry-run"),
    ]


def validate_connections(source, target):
    if (source["host"], str(source["port"]), source["dbname"]) != (
        "127.0.0.1",
        "5432",
        "enterprise_erp",
    ):
        raise ValueError("来源必须是已核对的本机 enterprise_erp:5432")
    if target["host"] != "127.0.0.1" or str(target["port"]) != "55432":
        raise ValueError("恢复必须使用独立的本机 55432 实例")
    if not target["dbname"].startswith("mmos_org_rehearsal_"):
        raise ValueError("拒绝向非演练库恢复")


def validate_sequence_change(before, after):
    if set(before) != set(after):
        raise ValueError("序列集合发生变化")
    for name, value in before.items():
        expected = [value[0] + 1, True] if name == "django_migrations_id_seq" else value
        if after[name] != expected:
            raise ValueError("非预期序列变化: " + name)


def run(*args, **kwargs):
    return subprocess.run(args, check=True, timeout=180, **kwargs)


def digest_rows(rows):
    digest = hashlib.sha256()
    count = 0
    for row in rows:
        digest.update(row[0].encode("utf-8"))
        digest.update(b"\n")
        count += 1
    return {"count": count, "sha256": digest.hexdigest()}


def _text_array(tokens, start, *, whole_cast):
    """只接受两种已观察的 varchar 字面量数组转 text 形式，其他表达式保持原样。"""
    index = start + (3 if whole_cast else 2)
    values = []
    while index < len(tokens):
        if not whole_cast:
            if tokens[index] != "(":
                return None
            index += 1
        literal = tokens[index]
        if not literal.startswith("'") or tokens[index + 1 : index + 4] != [
            "::",
            "character",
            "varying",
        ]:
            return None
        index += 4
        if not whole_cast:
            if tokens[index : index + 3] != [")", "::", "text"]:
                return None
            index += 3
        values.extend([literal, "::", "text"])
        if index < len(tokens) and tokens[index] == ",":
            values.append(",")
            index += 1
            continue
        suffix = ["]", ")", "::", "text", "[", "]"] if whole_cast else ["]"]
        if tokens[index : index + len(suffix)] != suffix:
            return None
        return index + len(suffix), ["ARRAY", "[", *values, "]"]
    return None


def canonical_schema_sql(definition):
    # SQL 字符串/引号标识符是不可分 token，不对字符串内部做 regex 替换。
    tokens = re.findall(
        r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|[a-zA-Z_][a-zA-Z_0-9]*|\d+|::|[^\s]",
        definition,
    )
    result, index = [], 0
    while index < len(tokens):
        whole_cast = tokens[index : index + 3] == ["(", "ARRAY", "["]
        element_cast = tokens[index : index + 2] == ["ARRAY", "["]
        parsed = (
            _text_array(tokens, index, whole_cast=whole_cast)
            if (whole_cast or element_cast)
            else None
        )
        if parsed:
            index, replacement = parsed
            result.extend(replacement)
        else:
            result.append(tokens[index])
            index += 1
    return " ".join(result)


def fingerprint(conn):
    conn.execute("SET TIME ZONE 'UTC'")
    tables = [
        r[0]
        for r in conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"
        )
    ]
    result = {"tables": {}, "sequences": {}}
    for table in tables:
        query = sql.SQL(
            'SELECT row_to_json(t)::text FROM public.{} t ORDER BY row_to_json(t)::text COLLATE "C"'
        ).format(sql.Identifier(table))
        with conn.cursor() as cursor:
            cursor.execute(query)
            result["tables"][table] = digest_rows(cursor)
    for (name,) in conn.execute(
        "SELECT sequencename FROM pg_sequences WHERE schemaname='public' ORDER BY sequencename"
    ):
        value = conn.execute(
            sql.SQL("SELECT last_value,is_called FROM public.{}").format(sql.Identifier(name))
        ).fetchone()
        result["sequences"][name] = list(value)
    result["schema"] = digest_rows(
        conn.execute(
            "SELECT concat_ws('|',table_name,column_name,data_type,is_nullable,column_default) "
            "FROM information_schema.columns WHERE table_schema='public' "
            "ORDER BY table_name,ordinal_position"
        )
    )
    result["constraints"] = digest_rows(
        (canonical_schema_sql(row[0]),)
        for row in conn.execute(
            "SELECT concat_ws('|',r.relname,c.conname,pg_get_constraintdef(c.oid)) "
            "FROM pg_constraint c JOIN pg_class r ON r.oid=c.conrelid "
            "JOIN pg_namespace n ON n.oid=r.relnamespace WHERE n.nspname='public' "
            "ORDER BY r.relname,c.conname"
        )
    )
    result["indexes"] = digest_rows(
        (canonical_schema_sql(row[0]),)
        for row in conn.execute(
            "SELECT concat_ws('|',tablename,indexname,indexdef) FROM pg_indexes "
            "WHERE schemaname='public' ORDER BY tablename,indexname"
        )
    )
    # 仅诊断 schema 定义，不含业务行；报告仍受目录 ACL 限制。
    result["constraint_definitions"] = {
        name: canonical_schema_sql(definition)
        for name, definition in conn.execute(
            "SELECT r.relname || '.' || c.conname, pg_get_constraintdef(c.oid) "
            "FROM pg_constraint c JOIN pg_class r ON r.oid=c.conrelid "
            "JOIN pg_namespace n ON n.oid=r.relnamespace WHERE n.nspname='public'"
        )
    }
    result["index_definitions"] = {
        name: canonical_schema_sql(definition)
        for name, definition in conn.execute(
            "SELECT tablename || '.' || indexname, indexdef "
            "FROM pg_indexes WHERE schemaname='public'"
        )
    }
    return result


def snapshot(conn):
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        return fingerprint(conn)


def main():
    if not __debug__:
        raise RuntimeError("演练不得使用 Python 优化模式关闭安全断言")
    token = uuid4().hex
    target = {
        "host": "127.0.0.1",
        "port": "55432",
        "dbname": "mmos_org_rehearsal_" + token,
        "user": "postgres",
        "password": uuid4().hex,
        "connect_timeout": 5,
    }
    source = {
        "host": os.environ.get("POSTGRES_HOST", "127.0.0.1"),
        "port": os.environ.get("POSTGRES_PORT", "5432"),
        "dbname": os.environ.get("POSTGRES_DB", "enterprise_erp"),
        "user": os.environ.get("POSTGRES_USER", "enterprise_erp"),
        "password": os.environ.get("POSTGRES_PASSWORD", "change-me"),
        "connect_timeout": 5,
    }
    validate_connections(source, target)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 55432))  # 占用则退出，不接管已有服务。
    port = run(
        "docker", "port", SOURCE_CONTAINER, "5432/tcp", capture_output=True, text=True
    ).stdout.strip()
    if port != "127.0.0.1:5432":
        raise ValueError("来源容器的端口与核对地址不一致")
    directory = ROOT / "scratch" / "organization-upgrade" / ("rehearsal-" + token)
    run("git", "check-ignore", "scratch/organization-upgrade", cwd=ROOT, capture_output=True)
    directory.mkdir(parents=True, exist_ok=False)
    if os.name == "nt":
        user = run("whoami", capture_output=True, text=True).stdout.strip()
        run(
            "icacls",
            str(directory),
            "/inheritance:r",
            "/grant:r",
            user + ":(OI)(CI)F",
            "SYSTEM:(OI)(CI)F",
            capture_output=True,
        )
    else:
        directory.chmod(0o700)
    archive = directory / "database.dump"
    report = {
        "source": {"database": source["dbname"], "port": 5432},
        "target": {"database": target["dbname"], "port": 55432},
        "passed": False,
    }
    with psycopg.connect(**source) as conn, conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        assert 180000 <= int(conn.execute("SHOW server_version_num").fetchone()[0]) < 190000
        assert conn.execute("SELECT current_database()").fetchone()[0] == "enterprise_erp"
        exported = conn.execute("SELECT pg_export_snapshot()").fetchone()[0]
        report["before"] = fingerprint(conn)
        with archive.open("xb") as output:
            run(
                "docker",
                "exec",
                SOURCE_CONTAINER,
                "sh",
                "-c",
                'exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" '
                '--format=custom --snapshot "$1"',
                "rehearsal",
                exported,
                stdout=output,
            )
    with archive.open("rb") as stream:
        report["archive_sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
    print("只读一致快照已导出；启动独立 PG18 恢复演练。", flush=True)
    container = None
    try:
        environment = dict(os.environ, POSTGRES_PASSWORD=target["password"])
        container = run(
            "docker",
            "run",
            "--detach",
            "--rm",
            "--name",
            "mmos-org-" + token,
            "--label",
            LABEL + "=" + token,
            "--publish",
            "127.0.0.1:55432:5432",
            "--env",
            "POSTGRES_PASSWORD",
            "--env",
            "POSTGRES_DB=" + target["dbname"],
            "postgres:18-alpine",
            env=environment,
            capture_output=True,
            text=True,
        ).stdout.strip()
        deadline = time.monotonic() + 60
        while True:
            try:
                with psycopg.connect(**target) as conn:
                    assert (
                        180000
                        <= int(conn.execute("SHOW server_version_num").fetchone()[0])
                        < 190000
                    )
                break
            except psycopg.OperationalError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("新建演练实例未在 60 秒内就绪") from None
                time.sleep(1)
        run("docker", "cp", str(archive), container + ":/tmp/database.dump", capture_output=True)
        run(
            "docker",
            "exec",
            container,
            "pg_restore",
            "--list",
            "/tmp/database.dump",
            capture_output=True,
        )
        run(
            "docker",
            "exec",
            container,
            "pg_restore",
            "--username=postgres",
            "--dbname=" + target["dbname"],
            "--no-owner",
            "--no-acl",
            "--exit-on-error",
            "/tmp/database.dump",
            capture_output=True,
        )
        with psycopg.connect(**target) as conn:
            report["restored"] = snapshot(conn)
        if report["restored"] != report["before"]:
            for kind in ("constraint_definitions", "index_definitions"):
                for name, definition in report["before"][kind].items():
                    restored = report["restored"][kind].get(name)
                    if restored != definition:
                        print(
                            f"Schema 差异 {name}: 原定义={definition}; 恢复定义={restored}",
                            flush=True,
                        )
        assert report["restored"] == report["before"], "恢复内容/结构/序列不一致，禁止迁移"
        print("恢复后所有表内容、约束、索引及序列指纹一致；仅在演练库执行迁移。", flush=True)
        environment.update(
            POSTGRES_HOST=target["host"],
            POSTGRES_PORT=target["port"],
            POSTGRES_DB=target["dbname"],
            POSTGRES_USER=target["user"],
            DJANGO_SETTINGS_MODULE="erp_server.settings.test",
            TOS_ENABLED="false",
            FEISHU_SSO_ENABLED="false",
            FEISHU_APPROVAL_EVENTS_ENABLED="false",
        )
        server = ROOT / "apps" / "erp-server"
        for command in historical_rehearsal_commands():
            run(sys.executable, "manage.py", *command, cwd=server, env=environment)
        with psycopg.connect(**target) as conn:
            report["after"] = snapshot(conn)
            after = report["after"]
            for key in (
                "schema",
                "constraints",
                "indexes",
                "constraint_definitions",
                "index_definitions",
            ):
                assert after[key] == report["before"][key], key
            validate_sequence_change(report["before"]["sequences"], after["sequences"])
            for name, data in report["before"]["tables"].items():
                if name != "django_migrations":
                    assert after["tables"][name] == data, "迁移改动业务表: " + name
            assert set(after["tables"]) == set(report["before"]["tables"])
            with conn.transaction():
                conn.execute("SET TRANSACTION READ ONLY")
                # 本次原库已应用两条历史支线，只允许新增这一个归并记录。
                assert after["tables"]["django_migrations"]["count"] == (
                    report["before"]["tables"]["django_migrations"]["count"] + 1
                )
                assert conn.execute(
                    "SELECT count(*) FROM django_migrations WHERE app='annotation' AND "
                    "name='0046_reconcile_customer_sequence_history'"
                ).fetchone() == (1,)
                history = digest_rows(
                    conn.execute(
                        "SELECT row_to_json(t)::text FROM public.django_migrations t "
                        "WHERE NOT (app='annotation' AND "
                        "name='0046_reconcile_customer_sequence_history') "
                        'ORDER BY row_to_json(t)::text COLLATE "C"'
                    )
                )
                assert history == report["before"]["tables"]["django_migrations"], (
                    "旧迁移记录主键、名称或时间发生变化"
                )
        report["passed"] = True
        print("演练通过：所有业务表零内容改动，序列及权限关联保留。", flush=True)
    finally:
        report["container_removed"] = False
        if container:
            label = run(
                "docker",
                "inspect",
                "--format",
                '{{index .Config.Labels "' + LABEL + '"}}',
                container,
                capture_output=True,
                text=True,
            ).stdout.strip()
            if label != token:
                raise RuntimeError("容器所有权校验不通过，拒绝停止")
            run("docker", "stop", container, capture_output=True)
            report["container_removed"] = (
                subprocess.run(
                    ["docker", "inspect", container], capture_output=True, timeout=10
                ).returncode
                != 0
            )
        with (directory / "report.json").open("x", encoding="utf-8") as output:
            json.dump(report, output, ensure_ascii=False, indent=2)
        print("受控备份及脱敏指纹报告保留于: " + str(directory), flush=True)


if __name__ == "__main__":
    main()
