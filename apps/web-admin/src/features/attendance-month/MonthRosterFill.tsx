import { useMonthMutation as useMutation } from "./useMonthMutation";
import { useCallback, useRef, useState } from "react";
import { Alert, Button, Input, Select, Space, Table } from "antd";
import type { Schema } from "../projects/api";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import {
  attendanceFields,
  attendanceReason,
  emptyValues,
  type AttendanceValues,
} from "../attendance/presentation";
import { monthApi } from "./api";
import { monthReason } from "./presentation";
function RosterEntries({
  ownerId,
  month,
  monthId,
  target,
  onCreated,
  onDenied,
}: {
  ownerId: number;
  month: string;
  monthId: number;
  target: Schema["AttendanceMonthTarget"];
  onCreated: (id: number) => void;
  onDenied: (error: Error) => void;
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
    { refreshOnPermissionsChanged: true },
  );
  const [values, setValues] = useState<Record<number, AttendanceValues>>({}),
    [selected, setSelected] = useState<number[]>([]);
  const [validation, setValidation] = useState("");
  const [search, setSearch] = useState("");
  const mutation = useMutation(onDenied);
  const attempt = useRef<{ content: string; key: string } | undefined>(
    undefined,
  );
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  const people = state.data.items;
  const update = (id: number, field: keyof AttendanceValues, value: string) =>
    setValues((current) => ({
      ...current,
      [id]: { ...(current[id] || emptyValues()), [field]: value },
    }));
  const submit = () => {
    const body = {
      target_kind: target.target_type,
      target_id: target.target_id,
      rows: selected.map((person_id) => ({
        person_id,
        ...(values[person_id] || emptyValues()),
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
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Alert
        type="info"
        title="仅提交勾选人员的局部变更，保留本月其他项目、部门及人员的有效出勤。人员身份和归集对象不可修改。"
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
        scroll={{ x: 1350 }}
        pagination={{ pageSize: 20, showSizeChanger: false }}
        rowSelection={{
          selectedRowKeys: selected,
          preserveSelectedRowKeys: true,
          onChange: (keys) => setSelected(keys.map(Number)),
          getCheckboxProps: (row) => ({
            disabled: !row.eligible || !row.person_id,
            "aria-label": `填补 ${row.name}`,
          }),
        }}
        columns={[
          { title: "工号", dataIndex: "employee_no", width: 100 },
          { title: "姓名", dataIndex: "name", width: 100 },
          ...attendanceFields.map(([field, label]) => ({
            title: label,
            width: field === "remarks" ? 220 : 125,
            render: (_: unknown, row: Schema["AttendanceMonthRosterPerson"]) =>
              row.eligible && row.person_id ? (
                <Input
                  aria-label={`${row.name} ${label}`}
                  value={values[row.person_id]?.[field] || ""}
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
            width: 220,
            render: (_: unknown, row: Schema["AttendanceMonthRosterPerson"]) =>
              row.eligible ? "可填补" : attendanceReason(row.reason),
          },
        ]}
      />
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      {validation && <Alert type="error" title={validation} />}
      <Button
        type="primary"
        disabled={!selected.length || mutation.pending}
        loading={mutation.pending}
        onClick={submit}
      >
        提交所选人员填补
      </Button>
    </Space>
  );
}
export function MonthRosterFill({
  ownerId,
  month,
  onCreated,
  onDenied,
}: {
  ownerId: number;
  month: string;
  onCreated: (id: number) => void;
  onDenied: (error: Error) => void;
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
  const mutation = useMutation(onDenied);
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
          title="此 PM 和月份暂无可提报对象，请联系范围维护人员。"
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
        />
      )}
    </Space>
  );
}
