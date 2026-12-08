import { useMonthMutation as useMutation } from "./useMonthMutation";
import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Input, Select, Space, Steps, Table } from "antd";
import type { Schema } from "../projects/api";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import {
  attendanceFields,
  displayValue,
  monthReason,
  normalizeAttendanceValues,
  validateAttendanceRow,
  type AttendanceValues,
} from "./presentation";
import { monthApi } from "./api";
import { useAttendanceClockRefresh } from "../attendance-test-clock/context";
function RosterEntries({
  ownerId,
  month,
  monthId,
  target,
  onCreated,
  onDenied,
  onPendingChange,
}: {
  ownerId: number;
  month: string;
  monthId: number;
  target: Schema["AttendanceMonthTarget"];
  onCreated: (id: number) => void;
  onDenied: (error: Error) => void;
  onPendingChange?: (pending: boolean) => void;
}) {
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        monthApi.roster(
          ownerId,
          month,
          target.target_type,
          target.target_id,
          signal,
        ),
      [ownerId, month, target],
    ),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true },
  );
  useAttendanceClockRefresh(state.reload);
  const [values, setValues] = useState<Record<number, AttendanceValues>>({}),
    [selected, setSelected] = useState<number[]>([]);
  const [validation, setValidation] = useState("");
  const [fieldErrors, setFieldErrors] = useState<
    Record<number, Partial<Record<keyof AttendanceValues, true>>>
  >({});
  const [search, setSearch] = useState("");
  const [reviewing, setReviewing] = useState(false);
  const mutation = useMutation(onDenied);
  useEffect(() => {
    onPendingChange?.(mutation.pending);
  }, [mutation.pending, onPendingChange]);
  const attempt = useRef<{ content: string; key: string } | undefined>(
    undefined,
  );
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  const people = state.data.items;
  const invalidSelection = selected.some(id => !people.some(person => person.person_id === id && person.eligible));
  const selectionNotice = invalidSelection ? <Alert type="warning" title="部分已选人员已不可填报，请返回修改并重新核对名单。"
    action={<Button disabled={state.loading || mutation.pending} onClick={() => setSelected(current => current.filter(id => people.some(person => person.person_id === id && person.eligible)))}>移除失效选择</Button>} /> : null;
  const update = (id: number, field: keyof AttendanceValues, value: string) => {
    setValues((current) => ({
      ...current,
      [id]: { ...(current[id] || normalizeAttendanceValues()), [field]: value },
    }));
    setFieldErrors((current) => {
      const existing = current[id];
      if (!existing) return current;
      const nextRow = { ...existing };
      delete nextRow[field];
      if (field === "extra_amount") delete nextRow.remarks;
      return { ...current, [id]: nextRow };
    });
    if (validation) setValidation("");
  };
  const preview = () => {
    const nextErrors: Record<number, Partial<Record<keyof AttendanceValues, true>>> = {};
    const messages: string[] = [];
    const department = target.target_type === "DEPARTMENT";
    for (const personId of selected) {
      const person = people.find((item) => item.person_id === personId);
      const result = validateAttendanceRow(
        values[personId] || normalizeAttendanceValues(),
        { department },
      );
      if (result.messages.length) {
        nextErrors[personId] = Object.fromEntries(
          result.fields.map((field) => [field, true]),
        );
        messages.push(`${person?.name ?? `人员 #${personId}`}：${result.messages.join("、")}`);
      }
    }
    if (messages.length) {
      setFieldErrors(nextErrors);
      setValidation(messages.join("；"));
      return;
    }
    setFieldErrors({});
    setValidation("");
    setReviewing(true);
  };
  const submit = () => {
    const body = {
      target_kind: target.target_type,
      target_id: target.target_id,
      rows: selected.map((person_id) => ({
        person_id,
        ...(values[person_id] || normalizeAttendanceValues()),
      })),
    };
    const content = JSON.stringify(body);
    if (attempt.current?.content !== content)
      attempt.current = { content, key: createIdempotencyKey() };
    void mutation.run(
      () =>
        monthApi.fill(monthId, {
          ...body,
          idempotency_key: attempt.current!.key,
        }),
      (value) => {
        if (value.status === "FAILED") {
          setValidation(
            value.rows
              .flatMap((row) => row.errors)
              .map(monthReason)
              .join("；") || monthReason(value.error_code),
          );
          return;
        }
        onCreated(value.id);
      },
    );
  };
  if (reviewing)
    return (
      <div className="attendance-fill-review">
        <Steps
          size="small"
          current={1}
          items={[
            { title: "填写出勤" },
            { title: "核对填写内容" },
            { title: "确认提交" },
          ]}
        />
        <h3>确认填报内容</h3>
        <p className="attendance-month-note">
          {target.name}，本次提交 {selected.length}{" "}
          人。确认后提交，逾期需人事审核。
        </p>
        <Table
          size="small"
          rowKey="person_id"
          scroll={{ x: 960 }}
          dataSource={people.filter(
            (person) => person.person_id && selected.includes(person.person_id),
          )}
          pagination={{ pageSize: 10, showSizeChanger: false }}
          columns={[
            { title: "工号", dataIndex: "employee_no", width: 96 },
            { title: "姓名", dataIndex: "name", width: 96 },
            ...attendanceFields.map(([field, label]) => ({
              title: label,
              width:
                field === "remarks"
                  ? 220
                  : field === "performance_amount" || field === "extra_amount"
                    ? 108
                    : 96,
              render: (
                _: unknown,
                row: Schema["AttendanceMonthRosterPerson"],
              ) => displayValue(values[row.person_id!]?.[field]),
            })),
          ]}
        />
        {mutation.error && (
          <Alert type="error" title={mutation.error.message} />
        )}
        {validation && <Alert type="error" title={validation} />}
        {selectionNotice}
        <div className="attendance-submit-actions">
          <Button
            disabled={mutation.pending}
            onClick={() => setReviewing(false)}
          >
            返回修改
          </Button>
          <Button
            type="primary"
            disabled={!selected.length || mutation.pending || state.loading || invalidSelection}
            loading={mutation.pending}
            onClick={submit}
          >
            确认提交出勤
          </Button>
        </div>
      </div>
    );
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Steps
        size="small"
        current={0}
        items={[
          { title: "填写出勤" },
          { title: "核对填写内容" },
          { title: "确认提交" },
        ]}
      />
      <Input.Search
        aria-label="填补人员搜索"
        placeholder="按员工编号或姓名查找"
        allowClear
        onSearch={setSearch}
      />
      <Table
        size="small"
        rowKey={(row) => row.person_id ?? row.person_key}
        dataSource={people.filter(
          (person) =>
            !search ||
            person.employee_no.includes(search) ||
            person.name.includes(search),
        )}
        scroll={{ x: 1020 }}
        pagination={{ pageSize: 20, showSizeChanger: false }}
        rowSelection={{
          selectedRowKeys: selected,
          preserveSelectedRowKeys: true,
          onChange: (keys) => {
            const nextSelected = keys.map(Number);
            setSelected(nextSelected);
            setFieldErrors((current) =>
              Object.fromEntries(
                Object.entries(current).filter(([id]) => nextSelected.includes(Number(id))),
              ),
            );
            if (validation) setValidation("");
          },
          getCheckboxProps: (row) => ({
            disabled: !row.eligible || !row.person_id,
            "aria-label": `填补 ${row.name}`,
          }),
        }}
        columns={[
          { title: "工号", dataIndex: "employee_no", width: 88 },
          { title: "姓名", dataIndex: "name", width: 88 },
          ...attendanceFields.map(([field, label]) => ({
            title: label,
            width:
              field === "remarks"
                ? 180
                : field === "performance_amount" || field === "extra_amount"
                  ? 100
                  : 92,
            render: (_: unknown, row: Schema["AttendanceMonthRosterPerson"]) =>
              row.eligible && row.person_id ? (
                <Input
                  aria-label={`${row.name} ${label}`}
                  aria-invalid={Boolean(fieldErrors[row.person_id]?.[field])}
                  status={fieldErrors[row.person_id]?.[field] ? "error" : undefined}
                  inputMode={field === "employee_type" || field === "remarks" ? "text" : "decimal"}
                  value={values[row.person_id]?.[field] ?? ""}
                  disabled={mutation.pending}
                  onChange={(event) =>
                    update(row.person_id!, field, event.target.value)
                  }
                />
              ) : (
                "—"
              ),
          })),
          {
            title: "人员校验",
            width: 150,
            render: (_: unknown, row: Schema["AttendanceMonthRosterPerson"]) =>
              row.eligible && row.person_id ? "可填补" : monthReason(row.reason || "person_ineligible"),
          },
        ]}
      />
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      {validation && <Alert type="error" title={validation} />}
      {selectionNotice}
      <Button
        type="primary"
        disabled={!selected.length || mutation.pending || state.loading || invalidSelection}
        loading={mutation.pending}
        onClick={preview}
      >
        预览所选人员
      </Button>
    </Space>
  );
}
export function MonthRosterFill({
  ownerId,
  month,
  onCreated,
  onDenied,
  onPendingChange,
}: {
  ownerId: number;
  month: string;
  onCreated: (id: number) => void;
  onDenied: (error: Error) => void;
  onPendingChange?: (pending: boolean) => void;
}) {
  const state = useResource(
    useCallback(
      (signal: AbortSignal) => monthApi.targets(ownerId, month, signal),
      [ownerId, month],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const [targetKey, setTargetKey] = useState(""),
    [monthId, setMonthId] = useState<number>();
  const [rosterPending, setRosterPending] = useState(false);
  const mutation = useMutation(onDenied);
  const pending = mutation.pending || rosterPending;
  useEffect(() => {
    onPendingChange?.(pending);
  }, [pending, onPendingChange]);
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  const target = state.data.items.find(
    (item) => `${item.target_type}:${item.target_id}` === targetKey,
  );
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <label>
        填补归集对象
        <Select
          aria-label="填补归集对象"
          disabled={pending}
          style={{ width: 350, maxWidth: "100%" }}
          value={targetKey || undefined}
          placeholder="选择已授权项目或部门"
          options={state.data.items.map((item) => ({
            value: `${item.target_type}:${item.target_id}`,
            label: `${item.target_type === "PROJECT" ? "项目" : "部门"} · ${item.name}`,
          }))}
          onChange={(value) => {
            setTargetKey(value);
            setMonthId(undefined);
          }}
        />
      </label>
      {!state.data.items.length && (
        <Alert
          type="info"
          title="暂无可提报人员，请联系范围管理员。"
        />
      )}
      {target && !monthId && (
        <Button
          disabled={mutation.pending}
          loading={mutation.pending}
          onClick={() => {
            void mutation.run(
              () => monthApi.ensure({ owner_pm_id: ownerId, month }),
              (value) => setMonthId(value.id),
            );
          }}
        >
          载入对象人员名单
        </Button>
      )}
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      {target && monthId && (
        <RosterEntries
          key={`${targetKey}:${monthId}`}
          ownerId={ownerId}
          month={month}
          monthId={monthId}
          target={target}
          onCreated={onCreated}
          onDenied={onDenied}
          onPendingChange={setRosterPending}
        />
      )}
    </Space>
  );
}
