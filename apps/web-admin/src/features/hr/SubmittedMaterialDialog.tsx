import { useCallback } from "react";
import { Alert, Button, Descriptions, Modal, Space, Spin } from "antd";
import { ResourceState } from "../projects/ResourceState";
import { useResource } from "../projects/useResource";
import { materialMatchIssues } from "./materialMatchIssues";
import { hrApi } from "./api";

const attachmentLabels = { identity_file: "证件附件", education_file: "学历证明", bank_file: "银行卡附件" };

export function SubmittedMaterialDialog({ intakeId, close }: { intakeId: number; close: () => void }) {
  const load = useCallback((signal: AbortSignal) => hrApi.submittedOnboardingMaterial(intakeId, signal), [intakeId]);
  const state = useResource(load, { refreshOnPermissionsChanged: true });

  return <Modal open title="入职资料" onCancel={close} footer={null} width={650}>
    {state.error ? <ResourceState error={state.error} reload={state.reload} /> : !state.data ? <Spin /> : <>
      {state.data.has_registered_binding && state.data.match_issue && <Alert type="warning"
        title="已保留原建档关联。如需更正，请按人事信息变更流程处理。" />}
      <Descriptions column={1} size="small" items={[
        { key: "recruitment", label: "招聘编号", children: state.data.recruitment_number || "待核对" },
        { key: "match", label: "匹配状态", children: state.data.match_status },
        ...(state.data.match_issue ? [{ key: "match-issue", label: "关联异常",
          children: materialMatchIssues[state.data.match_issue] ?? "请核对招聘来源" }] : []),
        ...state.data.fields.map(({ label, value }) => ({
          key: label, label, children: typeof value === "boolean" ? (value ? "有" : "没有") : value || "—",
        })),
      ]} />
      <Space wrap>{state.data.attachments.map(field => <Button key={field} href={
        "/api/v1/hr/onboarding-materials/" + intakeId + "/attachments/" + field + "/"
      }>{attachmentLabels[field]}</Button>)}</Space>
    </>}
  </Modal>;
}
