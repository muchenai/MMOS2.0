import { useMonthMutation as useMutation } from "./useMonthMutation";
import { useCallback, useRef, useState } from "react";
import { Alert, Button, Input, Modal, Select, Table } from "antd";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { attendanceFields, displayValue } from "../attendance/presentation";
import { monthApi } from "./api";
import { MonthRowEditor, type MonthEditableRow } from "./MonthRowEditor";
import { monthReason } from "./presentation";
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
  const [page, setPage] = useState(1),
    [editing, setEditing] = useState<MonthEditableRow>();
  const [validation, setValidation] = useState("");
  const [search, setSearch] = useState("");
  const [targetType, setTargetType] = useState<"" | "PROJECT" | "DEPARTMENT">(
    "",
  );
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        monthApi.effective(monthId, (page - 1) * 20, signal, {
          search,
          target_type: targetType,
        }),
      [monthId, page, search, targetType],
    ),
    { refreshOnPermissionsChanged: true },
  );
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
        <Input.Search
          aria-label="搜索出勤明细"
          placeholder="项目、部门、姓名或工号"
          allowClear
          onSearch={(value) => {
            setSearch(value.trim());
            setPage(1);
          }}
        />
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
            setTargetType(value);
            setPage(1);
          }}
        />
        <Button onClick={state.reload}>刷新有效明细</Button>
      </div>
      {!state.data ? (
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <Table
          className="oa-scroll-table"
          size="small"
          rowKey="id"
          dataSource={state.data.items}
          scroll={{ x: 1550, y: 480 }}
          locale={{
            emptyText:
              search || targetType
                ? "没有符合筛选条件的出勤记录"
                : "本月尚无已生效的出勤记录",
          }}
          pagination={{
            current: page,
            pageSize: 20,
            total: state.data.total,
            showSizeChanger: false,
            onChange: setPage,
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
            { title: "版本", dataIndex: "version", width: 70 },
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
