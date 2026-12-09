import { useMonthMutation as useMutation } from "./useMonthMutation";
import { useCallback, useState } from "react";
import {
  Alert,
  Button,
  Checkbox,
  Input,
  Modal,
  Select,
  Space,
  Table,
} from "antd";
import type { Schema } from "../projects/api";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { useClampPage, usePersistedState } from "../../shared/navigation/usePersistedState";
import { monthApi } from "./api";

function normalizePage(raw: unknown): number {
  return typeof raw === "number" && Number.isInteger(raw) && raw >= 1 ? raw : 1;
}
function ScopeForm({
  initial,
  done,
  denied,
}: {
  initial?: Schema["AttendanceScopeOut"];
  done: () => void;
  denied: (error: Error) => void;
}) {
  const [owner, setOwner] = useState(initial?.owner_pm_id),
    [kind, setKind] = useState<"PROJECT" | "DEPARTMENT">(
      initial?.department_id ? "DEPARTMENT" : "PROJECT",
    ),
    [target, setTarget] = useState(
      initial?.project_id || initial?.department_id || undefined,
    ),
    [delegates, setDelegates] = useState(initial?.pa_delegate_ids || []),
    [from, setFrom] = useState(initial?.from_month || ""),
    [to, setTo] = useState(initial?.to_month || ""),
    [active, setActive] = useState(initial?.active ?? true),
    [personSearch, setPersonSearch] = useState(""),
    [targetSearch, setTargetSearch] = useState(""),
    [validation, setValidation] = useState("");
  const people = useResource(
    useCallback(
      (signal: AbortSignal) =>
        monthApi.scopeOptions("PERSON", personSearch, signal),
      [personSearch],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const targets = useResource(
    useCallback(
      (signal: AbortSignal) =>
        monthApi.scopeOptions(kind, targetSearch, signal),
      [kind, targetSearch],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const mutation = useMutation(denied);
  const peopleOptions = [
    ...(people.data?.items || []).map((item) => ({
      value: item.id,
      label: `${item.name}${item.employee_no ? ` (${item.employee_no})` : ""}`,
    })),
    ...(initial
      ? [
          { value: initial.owner_pm_id, label: initial.owner_pm_name },
          ...(initial.pa_delegate_ids || []).map((id, index) => ({
            value: id,
            label: initial.pa_delegate_names[index] || String(id),
          })),
        ]
      : []),
  ].filter(
    (item, index, items) =>
      items.findIndex((other) => other.value === item.value) === index,
  );
  const targetOptions = [
    ...(targets.data?.items || []).map((item) => ({
      value: item.id,
      label: `${item.code ? `${item.code} ` : ""}${item.name}`,
    })),
    ...(initial && kind === (initial.department_id ? "DEPARTMENT" : "PROJECT")
      ? [
          {
            value: initial.project_id || initial.department_id!,
            label: initial.target_name,
          },
        ]
      : []),
  ].filter(
    (item, index, items) =>
      items.findIndex((other) => other.value === item.value) === index,
  );
  const save = () => {
    if (
      !owner ||
      !target ||
      !/^\d{4}-\d{2}$/.test(from) ||
      (to && (!/^\d{4}-\d{2}$/.test(to) || to < from))
    ) {
      setValidation("请选择 PM 和归集对象，并填写有效月份范围");
      return;
    }
    const body = {
      owner_pm_id: owner,
      project_id: kind === "PROJECT" ? target : null,
      department_id: kind === "DEPARTMENT" ? target : null,
      from_month: from,
      to_month: to || null,
      pa_delegate_ids: delegates,
      active,
      ...(initial ? { version: initial.version } : {}),
    };
    void mutation.run(
      () =>
        initial
          ? monthApi.updateScope(initial.id, body)
          : monthApi.saveScope(body),
      done,
    );
  };
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Alert
        type="info"
        title="仅授权所选对象及月份；PA 代提须具备对象权限。"
      />
      <label>
        责任 PM
        <Select
          aria-label="责任 PM"
          showSearch
          filterOption={false}
          options={peopleOptions}
          value={owner}
          onSearch={setPersonSearch}
          onChange={setOwner}
          style={{ width: "100%" }}
        />
      </label>
      <label>
        归集类型
        <Select
          aria-label="归集类型"
          value={kind}
          options={[
            { value: "PROJECT", label: "项目" },
            { value: "DEPARTMENT", label: "标准部门/交付线" },
          ]}
          onChange={(value) => {
            setKind(value);
            setTarget(undefined);
            setTargetSearch("");
          }}
          style={{ width: "100%" }}
        />
      </label>
      <label>
        归集对象
        <Select
          aria-label="范围归集对象"
          showSearch
          filterOption={false}
          options={targetOptions}
          value={target}
          onSearch={setTargetSearch}
          onChange={setTarget}
          style={{ width: "100%" }}
        />
      </label>
      <label>
        代提 PA
        <Select
          aria-label="代提 PA"
          mode="multiple"
          showSearch
          filterOption={false}
          options={peopleOptions}
          value={delegates}
          onSearch={setPersonSearch}
          onChange={setDelegates}
          style={{ width: "100%" }}
        />
      </label>
      <label>
        起始月
        <Input
          aria-label="起始月"
          type="month"
          value={from}
          onChange={(event) => setFrom(event.target.value)}
        />
      </label>
      <label>
        截止月（留空持续有效）
        <Input
          aria-label="截止月"
          type="month"
          value={to}
          onChange={(event) => setTo(event.target.value)}
        />
      </label>
      <Checkbox
        checked={active}
        onChange={(event) => setActive(event.target.checked)}
      >
        范围启用
      </Checkbox>
      {(validation || mutation.error || people.error || targets.error) && (
        <Alert
          type="error"
          title={
            validation ||
            mutation.error?.message ||
            people.error?.message ||
            targets.error?.message
          }
        />
      )}
      <Button
        type="primary"
        disabled={mutation.pending}
        loading={mutation.pending}
        onClick={save}
      >
        保存责任范围
      </Button>
    </Space>
  );
}
export function MonthScopeConfiguration() {
  const [page, setPage] = usePersistedState("attendance.scope.page", 1, { normalize: normalizePage });
  const [editing, setEditing] = useState<Schema["AttendanceScopeOut"] | "NEW">();
  const state = useResource(
    useCallback(
      (signal: AbortSignal) => monthApi.scopes((page - 1) * 20, signal),
      [page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  useClampPage(state.data?.total, page, 20, setPage);
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Space>
        <Button type="primary" onClick={() => setEditing("NEW")}>
          新增责任范围
        </Button>
        <Button onClick={state.reload}>刷新范围</Button>
      </Space>
      {!state.data ? (
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <Table
          sticky
          size="small"
          rowKey="id"
          dataSource={state.data.items}
          scroll={{ x: 1000 }}
          pagination={{
            current: page,
            pageSize: 20,
            total: state.data.total,
            showSizeChanger: false,
            onChange: setPage,
          }}
          columns={[
            { title: "归属 PM", dataIndex: "owner_pm_name" },
            {
              title: "类型",
              render: (_, row) => (row.project_id ? "项目" : "部门/交付线"),
            },
            { title: "归集对象", dataIndex: "target_name" },
            { title: "生效起始月", dataIndex: "from_month" },
            {
              title: "截止月",
              dataIndex: "to_month",
              render: (value: string | null) => value || "持续有效",
            },
            {
              title: "代提 PA",
              dataIndex: "pa_delegate_names",
              render: (value: string[]) => value.join("、") || "—",
            },
            {
              title: "状态",
              dataIndex: "active",
              render: (value: boolean) => (value ? "启用" : "停用"),
            },
            {
              title: "操作",
              render: (_, row) => (
                <Button size="small" onClick={() => setEditing(row)}>
                  修改范围
                </Button>
              ),
            },
          ]}
        />
      )}
      {editing && state.data && (
        <Modal
          title={editing === "NEW" ? "新增出勤责任范围" : "修改出勤责任范围"}
          open
          footer={null}
          destroyOnHidden
          onCancel={() => setEditing(undefined)}
        >
          <ScopeForm
            initial={editing === "NEW" ? undefined : editing}
            done={() => {
              setEditing(undefined);
              state.reload();
            }}
            denied={(error) => {
              setEditing(undefined);
              state.deny(error);
            }}
          />
        </Modal>
      )}
    </Space>
  );
}
