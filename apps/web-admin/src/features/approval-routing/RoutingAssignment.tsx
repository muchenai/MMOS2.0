import { useCallback, useState } from "react";
import { Button, Modal, Table } from "antd";
import type { Schema } from "../projects/api";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { CandidateTable } from "./CandidateTable";
import { RoutingEditor } from "./RoutingEditor";
import { routingApi, sources } from "./api";
import { quotationPolicyKinds, quotationPolicyModes } from "./policyLabels";

export function RoutingAssignment({ assignment, taskId, onSaved, onDenied }: {
  assignment: Schema["RoutingAssignmentOut"];
  taskId: number;
  onSaved: () => void;
  onDenied: (error: Error) => void;
}) {
  const [open, setOpen] = useState(false);
  const entries = assignment.candidates?.flatMap(row => row.sources) ?? [];
  const people = [...new Set(entries.filter(row => row.kind === "person").map(row => row.id))];
  const departments = [...new Map(entries
    .filter(row => row.kind === "department")
    .map(row => [row.id, { id: row.id, include_descendants: row.include_descendants }]))
    .values()];
  const close = () => setOpen(false);
  const saved = () => {
    setOpen(false);
    onSaved();
  };
  const preview = (body: Schema["RoutingPolicyInput"]) => routingApi.previewReassignment(taskId, sources(body));
  const save = (body: Schema["RoutingPolicyInput"], preview_token: string) => routingApi.reassign(taskId, {
    ...sources(body), preview_token,
  });

  return (
    <section aria-label="审批分派">
      <h3>
        {assignment.quotation_policy_kind && assignment.quotation_policy_mode
          ? `本轮审批规则 · ${quotationPolicyKinds[assignment.quotation_policy_kind]} · ${quotationPolicyModes[assignment.quotation_policy_mode]} · 分派版本 ${assignment.assignment_version}`
          : assignment.routing_mode === "CONFIGURED"
          ? `按审批配置分派 · 冻结候选 · 分派版本 ${assignment.assignment_version}`
          : "旧规则 · 沿用原审批权限"}
      </h3>
      {["CONFIGURED", "QUOTATION_POLICY"].includes(assignment.routing_mode) && (
        <>
          <p>以下为分派时冻结名单；当前可处理操作以本页审核按钮为准。</p>
          <CandidateTable candidates={assignment.candidates ?? []} />
        </>
      )}
      {assignment.can_reassign && <Button aria-label="改派" onClick={() => setOpen(true)}>改派</Button>}
      {open && (
        <Modal
          open
          title="改派审批任务"
          footer={null}
          onCancel={close}
          destroyOnHidden
          width={800}
        >
          <RoutingEditor
            reassignment
            initial={{ version: assignment.assignment_version, enabled: true, person_ids: people, departments, reason: "" }}
            candidates={assignment.candidates}
            previewRequest={preview}
            saveRequest={save}
            onSaved={saved}
            onDenied={onDenied}
          />
        </Modal>
      )}
    </section>
  );
}

export function RoutingTaskQueue() {
  const [page, setPage] = useState(1);
  const state = useResource(
    useCallback((signal: AbortSignal) => routingApi.tasks((page - 1) * 20, signal), [page]),
    { refreshOnPermissionsChanged: true },
  );
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;

  return (
    <section className="settings-panel" aria-label="待办改派">
      <h2>待办改派</h2>
      <p className="group-note">调整正在审批中的任务分派，已完成的任务不受影响。</p>
      <Table
        scroll={{ x: 700 }}
        rowKey="id"
        dataSource={state.data.items}
        pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }}
        columns={[
          { title: "任务", dataIndex: "title" },
          { title: "业务对象", render: (_, row) => `${row.object_type === "project_quote" ? "首次报价" : row.object_type === "quotation_amendment" ? "报价修改" : "立项申请"} #${row.object_id ?? row.application_id ?? "—"}` },
          {
            title: "分派",
            render: (_, row) => (
              <RoutingAssignment assignment={row} taskId={row.id} onSaved={state.reload} onDenied={state.deny} />
            ),
          },
        ]}
      />
    </section>
  );
}
