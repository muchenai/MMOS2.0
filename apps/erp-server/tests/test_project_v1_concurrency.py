"""Independent PostgreSQL transactions, not mocks, exercise lock/unique races."""
# ruff: noqa: F811

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest
from django.db import close_old_connections, connection, connections
from ninja.errors import HttpError
from tests.test_project_v1 import actor, admin, setup_project, sso  # noqa: F401

from modules.annotation.models import Project, ProjectInitiationRequest
from modules.annotation.services import (
    create_project,
    reassign_project,
    update_project,
    void_project,
)
from modules.hr.models import Person
from modules.iam.models import User, UserPersonLink
from modules.iam.services import link_person

pytestmark = pytest.mark.django_db(transaction=True)


def simultaneous(*operations):
    barrier = Barrier(len(operations))

    def worker(operation):
        close_old_connections()
        try:
            actor = User.objects.get(is_superuser=True)
            barrier.wait(timeout=10)
            try:
                return operation(actor)
            except HttpError as exc:
                return exc.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=len(operations)) as pool:
        futures = [pool.submit(worker, operation) for operation in operations]
        return [future.result(timeout=20) for future in futures]


def test_simultaneous_first_idempotency_key_creates_once(setup_project):
    _, _, _, payload = setup_project
    results = simultaneous(
        lambda actor: create_project(actor, payload), lambda actor: create_project(actor, payload)
    )
    assert results[0]["project_id"] == results[1]["project_id"]
    assert Project.objects.count() == 1
    assert ProjectInitiationRequest.objects.count() == 1


def test_simultaneous_first_sequence_issues_unique_codes(setup_project):
    _, _, _, payload = setup_project
    results = simultaneous(
        *[
            lambda actor, n=n: create_project(
                actor, {**payload, "idempotency_key": f"parallel-{n}"}
            )
            for n in range(4)
        ]
    )
    codes = [row["project_code"] for row in results]
    assert len(set(codes)) == 4
    assert sorted(code[-4:] for code in codes) == ["0001", "0002", "0003", "0004"]


def test_parent_void_and_child_creation_cannot_both_succeed(setup_project):
    _, _, _, payload = setup_project
    actor = User.objects.get(is_superuser=True)
    parent = create_project(actor, payload)
    results = simultaneous(
        lambda actor: create_project(
            actor, {**payload, "parent_id": parent["project_id"], "idempotency_key": "child-race"}
        ),
        lambda actor: void_project(actor, parent["project_id"], {"version": 1, "reason": "取消"}),
    )
    assert sum(isinstance(result, dict) for result in results) == 1
    assert 409 in results
    parent_row = Project.objects.get(pk=parent["project_id"])
    assert not (
        parent_row.status == "VOIDED" and parent_row.children.exclude(status="VOIDED").exists()
    )


def test_child_creation_and_parent_reassignment_have_consistent_lock_order(setup_project):
    _, _, _, payload = setup_project
    actor = User.objects.get(is_superuser=True)
    parent = create_project(actor, payload)
    replacement = Person.objects.create(employee_no="NEWPM", name="替补PM")
    results = simultaneous(
        lambda actor: create_project(
            actor,
            {
                **payload,
                "pm_id": replacement.pk,
                "parent_id": parent["project_id"],
                "idempotency_key": "assign-race",
            },
        ),
        lambda actor: reassign_project(
            actor, parent["project_id"], {"version": 1, "reason": "交接", "pm_id": replacement.pk}
        ),
    )
    assert all(isinstance(result, dict) for result in results)


def test_concurrent_updates_have_one_version_winner(setup_project):
    _, _, _, payload = setup_project
    project = create_project(User.objects.get(is_superuser=True), payload)
    results = simultaneous(
        lambda actor: update_project(
            actor, project["project_id"], {"version": 1, "remarks": "first"}
        ),
        lambda actor: update_project(
            actor, project["project_id"], {"version": 1, "remarks": "second"}
        ),
    )
    assert 409 in results
    assert sum(isinstance(result, dict) for result in results) == 1
    assert Project.objects.get(pk=project["project_id"]).version == 2


def test_linking_creator_while_creating_own_project_does_not_deadlock(setup_project):
    _, _, _, payload = setup_project
    _, creator = actor("SELFPM", permissions=("annotation.manage_all_projects",))
    person = Person.objects.create(employee_no="SELFPM", name="PMO兼项目经理")
    person_locked, user_locked = Event(), Event()

    def creation_checkpoint(execute, sql, params, many, context):
        result = execute(sql, params, many, context)
        if 'FROM "person"' in sql and "FOR UPDATE" in sql:
            # The real project transaction has acquired Person before IAM locks User.
            person_locked.set()
            assert user_locked.wait(timeout=10), "IAM never acquired its target User lock"
        return result

    def linking_checkpoint(execute, sql, params, many, context):
        result = execute(sql, params, many, context)
        if 'FROM "iam_user"' in sql and ("FOR UPDATE" in sql or "FOR NO KEY UPDATE" in sql):
            # Both transactions now hold the contested locks. Creation will insert
            # actor FKs, while linking attempts to acquire the already-held Person.
            user_locked.set()
        return result

    def create():
        close_old_connections()
        try:
            user = User.objects.get(pk=creator.pk)
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '10s'")
            with connection.execute_wrapper(creation_checkpoint):
                return create_project(user, {**payload, "pm_id": person.pk})
        finally:
            connections.close_all()

    def link():
        close_old_connections()
        try:
            assert person_locked.wait(timeout=10), "Creation never acquired Person"
            administrator = User.objects.get(is_superuser=True)
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '10s'")
            with connection.execute_wrapper(linking_checkpoint):
                return link_person(administrator, user_id=creator.pk, person_id=person.pk)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        creation = pool.submit(create)
        linking = pool.submit(link)
        project = creation.result(timeout=20)
        association = linking.result(timeout=20)
    assert project["pm_id"] == person.pk
    assert association == {"user_id": creator.pk, "person_id": person.pk}
    assert UserPersonLink.objects.filter(user=creator, person=person).count() == 1
    assert (
        ProjectInitiationRequest.objects.get(project_id=project["project_id"]).actor_id
        == creator.pk
    )
