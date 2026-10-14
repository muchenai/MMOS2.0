# Authorization revoke and archive Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add safe, single-record authorization removal with impact preview and permanent read-only archive.

**Architecture:** Remove a current binding (including its scopes) or a standalone person exception from live configuration only inside an atomic transaction that first persists its full snapshot in the existing immutable BusinessOperation log. The `authorization.deleted` event is the archive; a paginated archive endpoint filters those events. No restore, role deletion, mass deletion, or new archive table is needed.

**Tech Stack:** Django 5.2, Python 3.13, PostgreSQL 18, Django Ninja, React 19, TypeScript, Ant Design, Vitest, Pytest, Playwright.

**Spec:** Confirmed requirements below are the durable specification from the user conversation.

## Global Constraints

- Single current binding or standalone allow/deny exception only. No role/person/department/group deletion. Historical migration sources remain read-only in both permission modes.
- Only fresh, active superusers can preview or execute removal. Archive reading uses the existing permission-management read permission.
- Require a non-whitespace reason, maximum 1000 characters. Preview first, confirmation second. Removing deny rules may expand access and must be prominently warned.
- Keep complete original configuration, IDs, per-scope flags/validity/reason/members, role and target display snapshots, operator, timestamp and deletion reason. Existing audit immutability is the archive protection.
- A preview expires after 300 seconds, is actor/action/target/reason bound, and invalidates on configuration, mode, organization, assignment, identity, eligibility or effective-time changes. Check state before and after calculation and before committing removal.
- Only this isolated worktree may change. Main and business DB/services/4175 stay untouched. Tests use PostgreSQL container mmos-authorization-delete-pg18 at 127.0.0.1:55432, user mmos_test, password isolated-test-only, database namespace mmos_authorization_delete. Test settings derive a protected test database name.
- Preserve the six imported authorization-group UI files. Do not import unrelated MMOS2 documents. Do not push, merge, deploy, or mutate business records. Local branch checkpoint commits are permitted for task review.
- Backend routes call iam services; audit writes call audit services. Generated contracts and client must be refreshed. New behavior uses TDD. No new dependencies.

## Task 1: Transactional removal, archive API, generated contracts

**Files:**
- Create `apps/erp-server/src/modules/iam/use_cases/authorization_delete.py`
- Create `apps/erp-server/tests/test_authorization_delete.py`
- Modify `apps/erp-server/src/modules/iam/authorization_schemas.py`, `services.py`, `api.py`
- Modify `apps/erp-server/src/modules/audit/services.py`
- Regenerate `contracts/openapi/schema.json`, `packages/api-client/src/schema.d.ts` (verify actual generated path from package script).

**Interfaces:**
- `AuthorizationDelete`: strict `{kind: Literal['binding','exception'], id: PositiveId, reason: str}`.
- `AuthorizationDeleteSave`: delete input plus `preview_token: str`.
- `authorization_delete_preview(actor, data)` returns existing AuthorizationPreview shape.
- `authorization_delete(actor, data)` returns existing AuthorizationSaved shape.
- `authorization_archives(actor, search='', offset=0, limit=50)` returns AuthorizationEventPage.
- POST `/api/v1/iam/authorization/delete-preview`, POST `/api/v1/iam/authorization/delete`, GET `/api/v1/iam/authorization/archives`.
- Audit action `authorization.deleted`; before.configuration is the full archived snapshot, after.configuration contains kind/id and archived=true. Archives remain in normal change history too.

- [x] Write and run failing behavior tests in the new test file. Reuse employee/admin fixtures and save helper from tests/test_authorization.py through explicit import. A primary regression example:

```python
def test_delete_preview_does_not_change_live_authorization(admin, employee):
    person, _, _, _ = employee
    item = save(admin, kind='exception', person_id=person.pk,
                scopes=[{'permission_code': 'annotation.view_project', 'scope': 'self'}])
    payload = dict(kind='exception', id=item['id'], reason='撤销测试授权')
    preview = services.authorization_delete_preview(admin, payload)
    assert PermissionScope.objects.filter(pk=item['id']).exists()
    assert not BusinessOperation.objects.filter(action='authorization.deleted').exists()
    assert preview['affected_count'] == 1
    services.authorization_delete(admin, dict(payload, preview_token=preview['preview_token']))
    assert not PermissionScope.objects.filter(pk=item['id']).exists()
    assert services.authorization_explain(admin, person.pk)['operations'] == []
    assert services.authorization_archives(admin)['count'] == 1
```

- [x] Implement the schemas and service with the existing structure lock then revision row lock order. Load target by kind; exception requires binding=None. Reject a legacy binding, legacy exception, or binding containing any historical scope before simulation. Use dedicated signing salt `iam.authorization.delete`. Canonicalize and strip reason. Fresh-user checks occur under the lock.

```python
class AuthorizationDelete(StrictSchema):
    kind: Literal['binding', 'exception']
    id: PositiveId
    reason: str = Field(min_length=1, max_length=1000)

class AuthorizationDeleteSave(AuthorizationDelete):
    preview_token: str
```

- [x] Hash complete sorted configuration rows and M2M memberships (roles/permissions/bindings/scopes/cutover plus existing fingerprint) and time signature, not just revision. Preview computes person operations before/after in a rolled-back savepoint without creating archive events. Retain pre-simulation snapshots and recompute fingerprints/time after rollback. Reject a computation crossing an effective boundary. At commit validate token, snapshot and time before mutation; compare current-time signature against the pre-mutation signature using retained state or perform final check before mutation. Increment revision in the same transaction as archive+removal. Audit failure rolls everything back.

```python
with transaction.atomic():
    # Inside the outer lock-held transaction: archive write must succeed before delete.
    record_business_operation(actor=actor, action='authorization.deleted',
        object_type='authorization', object_id=target.pk,
        before={'configuration': snapshot},
        after={'configuration': {'kind': data['kind'], 'id': data['id'], 'archived': True}},
        reason=data['reason'])
    target.delete()
    revision.version += 1
    revision.save(update_fields=['version'])
```

- [x] Add tests for binding revocation retaining other grants; deleting deny broadens scope; disabled/future rules; full scope snapshot and immutable archive; actor demotion; source rejection; role/wrong-owner rejection; reason validation; token actor/reason/id/kind mismatch, replay and expiry; config/M2M/mode/eligibility/time changes; audit failure rollback; read permission/pagination/search; HTTP contract and runtime granular behavior. Use literal expected results, not the implementation's own projection to derive expected values.
- [x] Run targeted pytest with --reuse-db, Ruff check/format, Django check and migration drift check against isolated test connection. Run `pnpm api-client:generate`, verify generated output. Commit only Task 1 files after tests pass; report red/green evidence and exact commands.

## Task 2: Single-record delete dialog and archive viewing

**Files:**
- Create `apps/web-admin/src/features/permissions/PermissionDeleteDialog.tsx`
- Create `apps/web-admin/src/features/permissions/PermissionDeleteDialog.test.tsx`
- Modify `apps/web-admin/src/features/permissions/{api.ts,AuthorizationBindings.tsx,AuthorizationHistory.tsx,PermissionManagementPage.tsx,PermissionManagementPage.test.tsx}`
- Modify `tests/e2e/specs/authorization-groups.spec.ts`

**Interfaces:**
- Consumes Task 1 generated AuthorizationDelete/AuthorizationDeleteSave, AuthorizationPreview and AuthorizationEventPage DTOs and the three exact routes above.
- `permissionApi.deletePreview(body)`, `permissionApi.deleteAuthorization(body)`, `permissionApi.archives(search, offset, signal)`.
- `PermissionDeleteDialog({initial, data, onClose, onSaved, onDenied})`; initial is a current binding/exception record.
- Add `onDelete` to AuthorizationBindings props; only expanded current individual rows show delete.

- [x] Write failing component tests that open one expanded row and require reason + preview before confirm. Examples of critical assertions:

```typescript
expect(screen.getByRole('button', {name: '确认撤销并归档'})).toBeDisabled();
fireEvent.change(screen.getByLabelText('删除原因'), {target: {value: '清理测试授权'}});
fireEvent.click(screen.getByRole('button', {name: '预览删除影响'}));
await waitFor(() => expect(screen.getByRole('button', {name: '确认撤销并归档'})).toBeEnabled());
fireEvent.change(screen.getByLabelText('删除原因'), {target: {value: '补充原因'}});
expect(screen.getByRole('button', {name: '确认撤销并归档'})).toBeDisabled();
```

- [x] Implement a modal matching existing permission editor styling, showing exact record ID/type/target/role/scopes/validity, permanent archive semantics, and a warning for deny removal. Use OperationTable for before/after impact. Maintain generation counter: changed reason or closed modal invalidates late previews; starting another preview clears the old token. Confirmation consumes token before request so conflicts/errors require new preview; pending action prevents duplicates. Never submit arbitrary record metadata.

```typescript
const body = {kind: initial.kind as 'binding' | 'exception', id: initial.id!, reason};
const token = preview.preview_token;
setPreview(undefined);
void mutation.run(() => permissionApi.deleteAuthorization({...body, preview_token: token}), onSaved);
```

- [x] Close dialog on permission loss/403, reload current state and archive/history after success. Archived configuration stays read-only. Add an 已删除授权 tab backed by paginated archives query; show operator/time/reason and original full snapshot detail using existing event details. Keep historical-source tab separate and never add delete on group/role/archive rows.
- [x] Test deny warning, exact target request, no historical/readonly buttons, reason-change and late-response invalidation, 409 repreview, 403 close, success refresh, archive read-only pagination/detail, and management permission loss. Extend mocked Playwright workflow to exercise grouped delete-preview-confirm-archive on an isolated Vite port (not4175).
- [x] Run frontend ESLint, TypeScript, permission Vitest suite and focused Playwright. Run `pnpm contracts:check`, final backend related regression, review full diff, update plan checks and add a user-facing completion note including test evidence and no business deployment. Commit only this task's files; no merge/push.
