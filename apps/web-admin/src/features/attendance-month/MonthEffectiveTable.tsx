import {
  monthQuery,
  monthQueryId,
  parsePositiveMonthId,
  resolveAttendanceSnapshot,
  setMonthQuery,
  syncAttendanceStoreFromUrl,
} from "./navigation";
import { useMonthMutation as useMutation } from "./useMonthMutation";
import { useCallback, useContext, useEffect, useRef, useState } from "react";
import { Alert, Button, Modal, Select, Table } from "antd";
import { PilotNavigationContext } from "../../shared/navigation/pilotNavigation";
import { useClampPage } from "../../shared/navigation/usePersistedState";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { monthApi } from "./api";
import { MonthRowEditor, type MonthEditableRow } from "./MonthRowEditor";
import { attendanceFields, displayValue, monthReason } from "./presentation";
export function MonthEffectiveTable({
  monthId,
  ownerName,
  month,
  writable,
  changed,
}: {
  monthId: number;
  ownerName: string;
  month: string;
  writable: boolean;
  changed: (id: number) => void;
}) {
  const store = useContext(PilotNavigationContext)?.store ?? null;
  const [initialSnapshot] = useState(() => resolveAttendanceSnapshot(store));
  const [page, setPage] = useState(() =>
    Math.min(parsePositiveMonthId(initialSnapshot.params.page) || 1, 1000000),
  );
  const [editing, setEditing] = useState<MonthEditableRow>();
  const [validation, setValidation] = useState("");
  const [search, setSearch] = useState(() => initialSnapshot.params.search ?? "");
  const [targetType, setTargetType] = useState<"" | "PROJECT" | "DEPARTMENT">(() =>
    initialSnapshot.params.target_type === "PROJECT"
      ? "PROJECT"
      : initialSnapshot.params.target_type === "DEPARTMENT"
        ? "DEPARTMENT"
        : "",
  );
  const [targetId, setTargetId] = useState<number | undefined>(() => {
    const initialType =
      initialSnapshot.params.target_type === "PROJECT" ||
      initialSnapshot.params.target_type === "DEPARTMENT"
        ? initialSnapshot.params.target_type
        : "";
    return initialType ? parsePositiveMonthId(initialSnapshot.params.target_id) : undefined;
  });
  useEffect(() => {
    if (!store) return;
    if (initialSnapshot.explicit) {
      syncAttendanceStoreFromUrl(store);
    } else if (Object.keys(initialSnapshot.params).length > 0) {
      setMonthQuery(initialSnapshot.params, store);
    }
  }, [initialSnapshot, store]);
  useEffect(() => {
    const onPopState = () => {
      const nextType =
        monthQuery("target_type") === "PROJECT"
          ? "PROJECT"
          : monthQuery("target_type") === "DEPARTMENT"
            ? "DEPARTMENT"
            : "";
      setPage(Math.min(monthQueryId("page") || 1, 1000000));
      setSearch(monthQuery("search"));
      setTargetType(nextType);
      setTargetId(nextType ? monthQueryId("target_id") : undefined);
      syncAttendanceStoreFromUrl(store);
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, [store]);
  const targets = useResource(useCallback((signal: AbortSignal) => monthApi.effectiveTargets(monthId, signal), [monthId]), { refreshOnPermissionsChanged: true });
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        monthApi.effective(monthId, (page - 1) * 20, signal, {
          search,
          target_type: targetType,
          ...(targetId ? {target_id: targetId} : {}),
        }),
      [monthId, page, search, targetType, targetId],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const changePage = useCallback(
    (nextPage: number) => {
      setMonthQuery({ page: nextPage }, store);
      setPage(nextPage);
    },
    [store],
  );
  useClampPage(state.data?.total, page, 20, changePage);
  const hasFilters = Boolean(search || targetType || targetId !== undefined);
  const clearFilters = () => {
    setMonthQuery({ search: undefined, target_type: undefined, target_id: undefined, page: 1 }, store);
    setSearch("");
    setTargetType("");
    setTargetId(undefined);
    setPage(1);
  };
  const mutation = useMutation((error) => {
    setEditing(undefined);
    state.deny(error);
  });
  const attempt = useRef<{ content: string; key: string } | undefined>(
    undefined,
  );
  if (!writable && editing) setEditing(undefined);
  return (
    <>
      <div className="attendance-month-filters">
        <Select
          id={`attendance-effective-target-${monthId}`}
          aria-label="出勤归集类型"
          value={targetType}
          options={[
            { value: "", label: "全部归集类型" },
            { value: "PROJECT", label: "项目" },
            { value: "DEPARTMENT", label: "部门 / 交付线" },
          ]}
          onChange={(value) => {
            setMonthQuery({ target_type: value, target_id: undefined, page: 1 }, store);
            setTargetType(value);
            setTargetId(undefined);
            setPage(1);
          }}
        />
        <Select id={`attendance-effective-object-${monthId}`} aria-label="归集对象" value={targetId} disabled={!targetType} allowClear placeholder="全部对象" loading={targets.loading} options={(targets.data?.items || []).filter((item) => item.target_type === targetType).map((item) => ({value: item.target_id, label: item.name}))} onChange={(value) => { setMonthQuery({ target_id: value, page: 1 }, store); setTargetId(value); setPage(1); }} />
        <ControlledSearchInput
          aria-label="搜索出勤明细"
          placeholder="姓名或工号"
          value={search}
          onSearch={(value) => {
            setMonthQuery({ search: value, page: 1 }, store);
            setSearch(value);
            setPage(1);
          }}
        />
        {hasFilters && <Button onClick={clearFilters}>清除条件</Button>}
        {targets.error && <ResourceState error={targets.error} reload={targets.reload} />}
      </div>
      {!state.data ? (
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <Table
          sticky
          className="oa-scroll-table"
          size="small"
          rowKey="id"
          dataSource={state.data.items}
          scroll={{ x: 1550, y: 480 }}
          locale={{
            emptyText:
              search || targetType
                ? "暂无匹配记录"
                : "暂无有效出勤",
          }}
          pagination={{
            current: page,
            pageSize: 20,
            total: state.data.total,
            showSizeChanger: false,
            onChange: changePage,
          }}
          columns={[
            {
              title: "类型",
              dataIndex: "target_type",
              width: 100,
              render: (value: string) =>
                value === "PROJECT" ? "项目" : "部门/交付线",
            },
            { title: "归集对象", dataIndex: "target_name", width: 180 },
            { title: "工号", dataIndex: "employee_no", width: 100 },
            { title: "姓名", dataIndex: "name", width: 100 },
            ...attendanceFields.map(([field, label]) => ({
              title: label,
              width: field === "remarks" ? 220 : 120,
              render: (_: unknown, row: MonthEditableRow) =>
                displayValue(row.values[field]),
            })),
            {
              title: "生效时间",
              dataIndex: "effective_at",
              width: 170,
              render: formatDateTime,
            },
            {
              title: "操作",
              width: 95,
              fixed: "right",
              render: (_: unknown, row: (typeof state.data.items)[number]) =>
                writable && row.can_edit ? (
                  <Button
                    size="small"
                    onClick={() => {
                      setValidation("");
                      setEditing(row);
                    }}
                  >
                    修改
                  </Button>
                ) : (
                  "—"
                ),
            },
          ]}
        />
      )}
      {writable && editing && state.data && (
        <Modal
          title="修改本月有效出勤"
          open
          footer={null}
          destroyOnHidden
          onCancel={() => setEditing(undefined)}
        >
          <MonthRowEditor
            key={`${editing.id}:${editing.version}`}
            row={editing}
            ownerName={ownerName}
            month={month}
            pending={mutation.pending}
            onSave={(id, version, values) => {
              const content = JSON.stringify({ id, version, values });
              if (attempt.current?.content !== content)
                attempt.current = { content, key: createIdempotencyKey() };
              void mutation.run(
                () =>
                  monthApi.edit(id, {
                    version,
                    values,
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
                  setEditing(undefined);
                  changed(value.id);
                },
              );
            }}
          />
          {mutation.error && (
            <Alert type="error" title={mutation.error.message} />
          )}
          {validation && <Alert type="error" title={validation} />}
        </Modal>
      )}
    </>
  );
}
