import { useState } from "react";
import { Button, Modal } from "antd";
import type { Schema } from "../projects/api";
import { CandidateTable } from "./CandidateTable";
import { RoutingEditor } from "./RoutingEditor";
import { routingApi, sources } from "./api";
import { quotationPolicyKinds, quotationPolicyModes } from "./policyLabels";

export function RoutingAssignment({ assignment, taskId, onSaved, onDenied, compact = false }: {
  assignment: Schema["RoutingAssignmentOut"];
  taskId: number;
  compact?: boolean;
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
      {!compact && <><h3>
        {assignment.quotation_policy_kind && assignment.quotation_policy_mode
          ? `本轮审批规则 · ${quotationPolicyKinds[assignment.quotation_policy_kind]} · ${quotationPolicyModes[assignment.quotation_policy_mode]} · 分派版本 ${assignment.assignment_version}`
          : assignment.routing_mode === "CONFIGURED"
          ? `按审批配置分派 · 冻结候选 · 分派版本 ${assignment.assignment_version}`
          : "旧规则 · 沿用原审批权限"}
      </h3>
      {["CONFIGURED", "QUOTATION_POLICY"].includes(assignment.routing_mode) && (
        <>
          <p>名单为分派时记录，是否可审批仍按当前身份和权限校验。</p>
          <CandidateTable candidates={assignment.candidates ?? []} />
        </>
      )}
      </>}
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
