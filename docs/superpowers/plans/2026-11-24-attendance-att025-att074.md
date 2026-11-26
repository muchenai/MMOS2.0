# ATT-025 与 ATT-074 出勤读取修复实施方案

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task with review checkpoints. Each task ends with an independently testable result.

**Goal:** 让出勤在线表只按指定输入模板第三行的严格读取 b80c9d 子表第三行字段，并在项目编号对应的项目名称不一致时自动跳过异常行，不再提供名称差异确认放行。

**Architecture:** 保留 integration 模块的只读表格解析边界。把出勤表头校验收敛到一个共享解析器，所有出勤读取入口复用同一套第三行、精确字段规则。整表批次在预览阶段把项目名称不一致标为行级异常，确认阶段只提交无异常行，继续保留通用的“排除异常行”确认用于其他异常。

**Tech Stack:** Python 3.13、Django 5.2、Django Ninja、Pytest、React 19、TypeScript、Ant Design、Vitest、Playwright。

**Spec:** ATT-025、ATT-074；本次用户确认以 b80c9d 子表第三行为来源标准，并保留现有项目名称严格校验与删除名称差异放行路径。

## Global Constraints

- 表头字段按 b80c9d 第三行的 10 个来源字段逐字匹配，读取后映射到现有内部字段。
- 只读取第三行作为表头，第三行之前的说明行不参与候选识别，第三行之后的行才是数据行。
- 不改变历史已保存快照，不为本次修复新增数据库迁移。
- 项目名称比较只允许当前项目标准名称，不能使用来源旧名称、别名或人工确认绕过。
- 保留行级异常证据和源行号，名称不一致行不得写入有效出勤。
- 泛化的“确认排除异常行”仍可用于混合异常批次，名称差异不再拥有单独确认控件。
- 浏览器页面验收使用 Codex 内置浏览器，不能用外部 Chrome/Edge替代。
- 不输出飞书表格中的员工工资、金额或原始个人数据到日志。

## 现状核对与来源契约

当前代码证据如下。

- `apps/erp-server/src/modules/integration/attendance_headers.py` 会在前 100 行中寻找得分最高的表头，并把星号、空白、换行、别名归一化。
- `apps/erp-server/src/modules/annotation/use_cases/attendance_batches.py` 将来源项目名称放入 `accepted_project_names`，随后在确认阶段要求 `confirmed_name_project_ids`。
- `apps/web-admin/src/features/attendance/AttendanceBatchDetail.tsx` 展示“确认项目名称差异”复选框并把项目 ID 放入确认请求。

你已确认使用链接中的 b80c9d 子表第三行。该行包含 10 个来源字段，读取时按固定位置映射到内部“员工编号、成员、员工类型（线上/线下）、出勤总天数、提成/绩效、项目负责人、项目编号、项目名称、额外金额、备注”。来源没有“工资天数”，解析结果不伪造该字段，手工编辑路径仍保留现有内部字段。

### Task 1: 锁定第三行严格表头解析

**Files:**
- Modify: `apps/erp-server/src/modules/integration/attendance_headers.py`
- Test: `apps/erp-server/src/modules/integration/tests/test_attendance_sheet.py`
- Test: `apps/erp-server/src/modules/integration/tests/test_project_tables.py`
- Test: `apps/erp-server/src/modules/annotation/tests/test_confirmed_case_fixes.py`

**Interfaces:**
- Keep `parse_attendance_values(values)` as the only attendance header parser.
- Return `(tuple(ATTENDANCE_COLUMNS), tuple(ProjectTableRow))` for a valid source.
- Raise `ProjectTableSourceError("attendance_headers_not_found")` when fewer than three source rows exist.
- Raise `ProjectTableSourceError("missing_attendance_columns", missing_columns=tuple of canonical names)` when any canonical third-row field is missing or differs.
- Preserve `ProjectTableRow.source_row` as the physical row number beginning at 4.

- [ ] **Step 1: Replace candidate scanning with a fixed third-row check**

Use this shape in `attendance_headers.py`:

```python
HEADER_ROW_INDEX = 2

def _missing_headers(header):
    return tuple(
        expected
        for index, expected in enumerate(ATTENDANCE_COLUMNS)
        if index >= len(header) or header[index] != expected
    )

def parse_attendance_values(values):
    if len(values) <= HEADER_ROW_INDEX:
        raise ProjectTableSourceError("attendance_headers_not_found")

    header = values[HEADER_ROW_INDEX]
    missing = _missing_headers(header)
    if missing:
        raise ProjectTableSourceError(
            "missing_attendance_columns",
            missing_columns=missing,
        )
    if any(not _blank(value) for value in header[len(ATTENDANCE_COLUMNS):]):
        raise ProjectTableSourceError("invalid_attendance_headers")

    positions = tuple(enumerate(ATTENDANCE_COLUMNS))
    rows = []
    for source_row, row in enumerate(
        values[HEADER_ROW_INDEX + 1 :],
        start=HEADER_ROW_INDEX + 2,
    ):
        if all(_blank(value) for value in row):
            continue
        mapped = {
            name: row[index] if index < len(row) else None
            for index, name in positions
        }
        populated_columns = tuple(
            ATTENDANCE_COLUMNS[index]
            if index < len(ATTENDANCE_COLUMNS)
            else f"__unnamed_column_{index + 1}"
            for index, value in enumerate(row)
            if not _blank(value)
        )
        rows.append(
            ProjectTableRow(
                "",
                mapped,
                source_row=source_row,
                original_nonempty_columns=populated_columns,
            )
        )
    return tuple(ATTENDANCE_COLUMNS), tuple(rows)
```

Delete `normalize_attendance_header` and its alias map. Do not trim, translate, remove stars, collapse line breaks, reorder fields, or search other rows. Trailing physically formatted columns are allowed only when their third-row cells are blank.

- [ ] **Step 2: Confirm both SHEETS readers use the same parser**

Keep `read_attendance_sheet_source` and `read_project_table_source(locator, header_profile="ATTENDANCE")` as read-only callers of `parse_attendance_values`. Do not add a second header rule to either caller. The single-project reader must still use Formula plus UnformattedValue probes for source values, while the fixed third-row parser only compares the final header values.

- [ ] **Step 3: Update parser regression tests**

Replace alias and reordered-header success cases with these assertions.

```python
def test_header_on_fourth_row_is_not_used(monkeypatch):
    values = template()
    values[2] = []
    values[3] = HEADERS.copy()
    install_sheet(monkeypatch, values)
    with pytest.raises(ProjectTableSourceError, match="^missing_attendance_columns$"):
        read()

@pytest.mark.parametrize("index", range(len(HEADERS)))
def test_changed_third_row_header_fails_whole_read(monkeypatch, index):
    values = template()
    values[2][index] = ""
    install_sheet(monkeypatch, values)
    with pytest.raises(ProjectTableSourceError, match="^missing_attendance_columns$"):
        read()

@pytest.mark.parametrize("value", ["员工编号*", " 员工编号", "员工\n编号", "所在项目"])
def test_header_text_is_not_normalized(monkeypatch, value):
    values = template()
    values[2][0] = value
    install_sheet(monkeypatch, values)
    with pytest.raises(ProjectTableSourceError, match="^missing_attendance_columns$"):
        read()
```

Keep tests that prove row values are preserved exactly, blank data rows are skipped, and a missing standard column prevents any row snapshot from being accepted. Add the same third-row assertions to the generic project-table reader tests.

- [ ] **Step 4: Run the isolated parser tests**

Run:

```powershell
python -m pytest apps/erp-server/src/modules/integration/tests/test_attendance_sheet.py apps/erp-server/src/modules/integration/tests/test_project_tables.py apps/erp-server/src/modules/annotation/tests/test_confirmed_case_fixes.py -q
```

Expected result: all targeted tests pass, including both selected-sheet and single-project readers.

### Task 2: Make project-name mismatch a non-readable row

**Files:**
- Modify: `apps/erp-server/src/modules/annotation/use_cases/monthly_attendance.py`
- Modify: `apps/erp-server/src/modules/annotation/use_cases/attendance_batches.py`
- Test: `apps/erp-server/src/modules/annotation/tests/test_attendance_batches.py`
- Test: `apps/erp-server/src/modules/annotation/tests/test_monthly_attendance.py`
- Test: `apps/erp-server/tests/test_attendance231_changes.py`

**Interfaces:**
- `prepare_frozen_attendance` no longer accepts an allow-list of source project names.
- `AttendanceBatchConfirmInput.confirmed_name_project_ids` may remain as an optional deprecated compatibility field, but no service code may use it to make a mismatched row valid.
- `AttendanceBatchProjectOut.name_mismatch` remains a read-only summary indicator.
- `project_mismatch:project_name` remains the row-level error code.

- [ ] **Step 1: Remove the source-name allow-list**

Change `_normalize` and `prepare_frozen_attendance` so the project-name check always compares the source value with `s.source_snapshot["project_name"]`.

```python
for field in ("project_code", "project_name"):
    if field in raw and _text_value(raw[field]) != s.source_snapshot[field]:
        errors.append("project_mismatch:" + field)
```

Update `build_preview` to call `prepare_frozen_attendance(submission, raw_rows, lock_effective=lock_effective)`. A source name from `source_project_names` never becomes an accepted name.

- [ ] **Step 2: Remove the name-confirmation gate from batch confirmation**

In `_confirm_attendance_batch`, delete the `mismatches` set, the `confirmed_name_project_ids` validation, and the audit payload field. Keep the existing generic check that requires `exclude_errors=true` when any rows have errors. The valid list is the only list passed to `complete_frozen_attendance`, so rows with `project_mismatch:project_name` are skipped and never create a submission or effective row.

Preserve these outcomes.

- A project with only mismatched rows creates no child submission.
- A batch with another project containing valid rows can submit those valid rows after the generic error exclusion confirmation.
- A project with both matching and mismatched rows imports only matching rows.
- Passing a stale `confirmed_name_project_ids` value cannot change any of the above.

- [ ] **Step 3: Keep the safe projection**

Do not delete `source_project_names` or `name_mismatch` from the response. They are needed to explain why rows were skipped. Keep raw source values behind the existing read-scope checks, and retain row source numbers for correction.

- [ ] **Step 4: Replace backend regression tests**

Replace `test_name_difference_needs_explicit_confirmation_and_keeps_both_names` with tests that assert no name confirmation is needed and no mismatched row is effective.

```python
def test_name_difference_is_skipped_without_name_confirmation(batch_fixture):
    f = batch_fixture
    f.source[0] = integration.ProjectTableSnapshot(
        integration.ATTENDANCE_COLUMNS,
        (f.raw(**{"项目名称": "Source name"}),),
        True,
        "SOURCE",
        (),
        revision="802",
        content_digest="d" * 64,
    )
    batch = f.create()
    assert batch["projects"][0]["name_mismatch"] is True
    with pytest.raises(HttpError) as error:
        f.confirm(batch, exclude_errors=True)
    assert error.value.status_code == 422
    assert not models.MonthlyAttendanceSubmission.objects.exists()
    assert not models.EffectiveMonthlyAttendance.objects.exists()
```

Add a mixed-project case with one valid project and one mismatched project. Confirm with only `exclude_errors=True`, assert one child submission for the valid project and zero effective rows for the mismatched project. Add a stale-confirmation case that passes `confirmed_name_project_ids=[123]` and asserts the mismatch is still skipped.

- [ ] **Step 5: Run the backend attendance regression set**

Run:

```powershell
python -m pytest apps/erp-server/src/modules/annotation/tests/test_attendance_batches.py apps/erp-server/src/modules/annotation/tests/test_monthly_attendance.py apps/erp-server/tests/test_attendance231_changes.py -q
```

Expected result: row-level project-name mismatches remain visible as errors and never become effective attendance.

### Task 3: Remove the name-difference action from the web batch UI

**Files:**
- Modify: `apps/web-admin/src/features/attendance/AttendanceBatchDetail.tsx`
- Modify: `apps/web-admin/src/features/attendance/presentation.ts`
- Test: `apps/web-admin/src/features/attendance/AttendanceBatch.test.tsx`
- Test: `tests/e2e/project-specs/attendance-batch.spec.ts`

**Interfaces:**
- The confirm request keeps `version`, `role_choices`, `exclude_errors`, and `idempotency_key`.
- The UI no longer sends `confirmed_name_project_ids`.
- The project summary keeps a static status such as “名称不一致，已跳过”，with no checkbox or confirmation control.

- [ ] **Step 1: Remove name state and the name checkbox**

Delete the `names` state, its permission-reset cleanup, the name-specific part of `blocked`, and the checkbox branch in the “名称核对” column. Render “名称不一致，已跳过” when `project.name_mismatch` is true, otherwise render “—”.

- [ ] **Step 2: Remove the field from the outgoing request**

Build the mutation intent without `confirmed_name_project_ids`.

```typescript
intent.current ??= {
  version: batch.version,
  role_choices: choices,
  exclude_errors: excluded,
  idempotency_key: createIdempotencyKey(),
};
```

Leave the generic “确认排除异常行并保留原有效值” checkbox in place. It protects other row errors and is separate from project-name confirmation.

- [ ] **Step 3: Make the row reason explicit**

Map `project_mismatch:project_name` to “项目名称不一致，已跳过” in `batchRowReason`. Keep the existing project-code mismatch wording for `project_mismatch:project_code`.

- [ ] **Step 4: Update UI tests**

Assert that the name-difference checkbox is absent, the static skip status is visible, the submit button becomes enabled after only the generic error-exclusion checkbox, and the request body does not contain `confirmed_name_project_ids`.

- [ ] **Step 5: Update the browser flow**

In `tests/e2e/project-specs/attendance-batch.spec.ts`, remove the click on `确认 … 名称差异`. Assert the mismatch row is shown as skipped, tick only the generic exclusion checkbox, submit, and verify the mismatched project has no new effective row. Keep the valid-project assertions unchanged.

- [ ] **Step 6: Run the frontend tests**

Run:

```powershell
pnpm --dir apps/web-admin vitest run src/features/attendance/AttendanceBatch.test.tsx
pnpm --dir apps/web-admin typecheck
pnpm --dir apps/web-admin eslint src/features/attendance/AttendanceBatchDetail.tsx src/features/attendance/presentation.ts
```

Expected result: targeted Vitest, TypeScript, and ESLint checks pass.

### Task 4: Align user-facing template guidance and verification

**Files:**
- Modify: `apps/web-admin/src/features/attendance-month/MonthSource.tsx`
- Modify: `docs/runbooks/monthly-attendance.md`
- Modify: `docs/runbooks/attendance-pm-month.md` only where the active wording still says order is unrestricted
- No migration file

- [ ] **Step 1: Update template guidance**

State that the designated input sheet uses the fixed 10-column b80c9d standard and that the third row is the exact header row. Remove “顺序不限” because the parser now maps fixed third-row positions.

- [ ] **Step 2: Document mismatch behavior**

State that a row whose project code and project name do not match is retained as an error for correction and is skipped from effective attendance. State that no project-name confirmation is available. Keep the generic exclusion confirmation rule for other row errors.

- [ ] **Step 3: Run delivery checks**

Run:

```powershell
python -m ruff check apps/erp-server/src/modules/integration/attendance_headers.py apps/erp-server/src/modules/integration/use_cases/project_tables.py apps/erp-server/src/modules/annotation/use_cases/monthly_attendance.py apps/erp-server/src/modules/annotation/use_cases/attendance_batches.py apps/erp-server/src/modules/annotation/attendance_batch_schemas.py
python manage.py check
git diff --check
pnpm verify:static
```

If the schema field `confirmed_name_project_ids` is removed instead of retained as a deprecated compatibility field, also run `pnpm api-client:generate` and commit the regenerated OpenAPI and client files. The recommended minimal patch keeps the optional field and removes its effect, so no API contract regeneration is required.

## Acceptance Matrix

| 用例 | 通过条件 |
|---|---|
| ATT-025-1 | 第三行 10 列与 b80c9d 标准字符串逐字一致时，读取从第 4 行开始，数据值不被改写。 |
| ATT-025-2 | 第三行任一标准字段缺失、改字、加星号、换行、空格、别名或改顺序时，整表失败，错误包含缺失标准字段。 |
| ATT-025-3 | 第四行或更后出现完整表头时不能被识别为表头。 |
| ATT-025-4 | 选定子表读取和单项目读取对同一份表返回相同的表头/行号结果。 |
| ATT-074-1 | 项目编号有对应项目但项目名称不一致时，行显示 `project_mismatch:project_name`，不创建有效出勤。 |
| ATT-074-2 | 页面不显示“确认项目名称差异”复选框，名称不一致状态为“已跳过”。 |
| ATT-074-3 | 同批次存在其他有效项目时，只提交名称一致的有效行，名称不一致行不创建子单。 |
| ATT-074-4 | 仅有名称不一致行时，提交失败或无可提交有效行，数据库不产生新的有效出勤。 |
| ATT-074-5 | 旧客户端传入 `confirmed_name_project_ids` 也不能放行名称不一致行。 |

## 已确认来源

本次按用户确认的 b80c9d 子表第三行实施。


