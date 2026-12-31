import { useMonthMutation as useMutation } from "./useMonthMutation";
import { useCallback, useState } from "react";
import { Alert, Button, Input, Select, Space, Table } from "antd";
import type { Schema } from "../projects/api";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { useClampPage, usePersistedState } from "../../shared/navigation/usePersistedState";

import { monthApi } from "./api";
import { employeeNoColumn } from "./presentation";

function normalizePage(raw: unknown): number {
  return typeof raw === "number" && Number.isInteger(raw) && raw >= 1 ? raw : 1;
}
function Reconcile({
  row,
  done,
  denied,
}: {
  row: Schema["AttendanceDuplicateOut"];
  done: () => void;
  denied: (error: Error) => void;
}) {
  const [outcome, setOutcome] = useState<"NORMAL_SEGMENT" | "NEEDS_CORRECTION">(
      row.outcome === "NEEDS_CORRECTION"
        ? "NEEDS_CORRECTION"
        : "NORMAL_SEGMENT",
    ),
    [note, setNote] = useState(row.note);
  const mutation = useMutation(denied);
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <p>
        有效记录{" "}
        {row.effective_ids
          .map((id, index) => `#${id} v${row.versions[index]}`)
          .join("、")}
      </p>
      <Select
        aria-label={`${row.name} 核对结论`}
        value={outcome}
        onChange={setOutcome}
        options={[
          { value: "NORMAL_SEGMENT", label: "正常分段" },
          { value: "NEEDS_CORRECTION", label: "需要更正" },
        ]}
      />
      <Input.TextArea
        aria-label={`${row.name} 核对说明`}
        rows={2}
        maxLength={1000}
        value={note}
        onChange={(event) => setNote(event.target.value)}
        disabled={mutation.pending}
      />
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Button
        disabled={mutation.pending}
        loading={mutation.pending}
        onClick={() => {
          void mutation.run(
            () =>
              monthApi.reconcile({
                month: row.month,
                person_id: row.person_id,
                project_id: row.project_id,
                fingerprint: row.fingerprint,
                outcome,
                note: note.trim(),
              }),
            done,
          );
        }}
      >
        保存核对结论
      </Button>
    </Space>
  );
}
export function MonthDuplicates({ month }: { month: string }) {
  const [page, setPage] = usePersistedState("attendance.duplicates.page", 1, { normalize: normalizePage });
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        monthApi.duplicates(month, (page - 1) * 20, signal),
      [month, page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  useClampPage(state.data?.total, page, 20, setPage);
  return (
    <>
      <Alert
        type="info"
        title="跨 PM 重复出勤仍累计，请核对；明细变化后需重新核对。"
      />
      {!state.data ? (
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <Table
          sticky
          size="small"
          rowKey="fingerprint"
          scroll={{ x: 720 }}
          dataSource={state.data.items}
          pagination={{
            current: page,
            pageSize: 20,
            total: state.data.total,
            showSizeChanger: false,
            onChange: setPage,
          }}
          columns={[
            employeeNoColumn,
            { title: "姓名", dataIndex: "name" },
            { title: "项目", dataIndex: "project_name" },
            {
              title: "核对结论",
              dataIndex: "outcome",
              render: (value: string) =>
                value === "NORMAL_SEGMENT"
                  ? "正常分段"
                  : value === "NEEDS_CORRECTION"
                    ? "需要更正"
                    : "待核对",
            },
            { title: "说明", dataIndex: "note" },
          ]}
          expandable={{
            expandedRowRender: (row) => (
              <Reconcile key={row.fingerprint} row={row} done={state.reload} denied={state.deny} />
            ),
          }}
        />
      )}
    </>
  );
}
