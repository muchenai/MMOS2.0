import { useCallback, useState } from "react";
import { MaterialAttachmentCorrection, MaterialCorrection } from "./MaterialContactCorrection";
import { Alert, Button, Descriptions, Modal, Space, Spin, Tag } from "antd";
import { ResourceState } from "../projects/ResourceState";
import { useResource } from "../projects/useResource";
import { materialCheckLabels, materialMatchIssues } from "./materialMatchIssues";
import { hrApi } from "./api";

const attachmentLabels = { identity_file: "证件附件", education_file: "学历证明", bank_file: "银行卡附件（正反面）" };
const profileLabels = { contact: "联系资料", education: "学历与能力资料", personal: "本人及证件资料", bank: "银行资料" };

function materialFieldValue(value: unknown) {
  const hasValue = value !== null && value !== undefined && value !== "";
  const display = typeof value === "boolean" ? (value ? "有" : "没有") : hasValue ? String(value) : "—";
  return <Space size={6} wrap>
    <span>{display}</span>
    <Tag color={hasValue ? "green" : undefined}>{hasValue ? "已提供" : "待补齐"}</Tag>
  </Space>;
}

export function SubmittedMaterialDialog({ intakeId, close, onSaved }: {
  intakeId: number; close: () => void; onSaved?: () => void;
}) {
  const [saved, setSaved] = useState<string>();
  const load = useCallback((signal: AbortSignal) => hrApi.submittedOnboardingMaterial(intakeId, signal), [intakeId]);
  const state = useResource(load, { refreshOnPermissionsChanged: true });
  const savedCategory = (label: string) => { setSaved(label); state.reload(); onSaved?.(); };
  const reload = () => { setSaved(undefined); state.reload(); };

  return <Modal open title="入职资料" onCancel={close} footer={null} width={650}>
    {state.error ? <ResourceState error={state.error} reload={state.reload} /> : !state.data ? <Spin /> : <>
      {state.data.has_registered_binding && state.data.match_issue && <Alert type="warning"
        title="已保留原建档关联。如需更正，请按人事信息变更流程处理。" />}
      {saved && <Alert type="success" showIcon title={saved + "已更正"} />}
      <Descriptions column={1} size="small" items={[
        { key: "recruitment", label: "招聘编号", children: state.data.recruitment_number || "待核对" },
        { key: "match", label: "匹配状态", children: state.data.match_status },
        ...(state.data.material_check ? [{
          key: "completeness", label: "本人资料", children: materialCheckLabels[state.data.material_check.state],
        }] : []),
        ...(state.data.material_check?.missing_fields?.length ? [{
          key: "missing", label: "本人须补齐", children: state.data.material_check.missing_fields.join("、"),
        }] : []),
        ...(state.data.match_issue ? [{ key: "match-issue", label: "关联异常",
          children: materialMatchIssues[state.data.match_issue] ?? "请核对招聘来源" }] : []),
        ...state.data.fields.map(({ label, value }) => ({ key: label, label, children: materialFieldValue(value) })),
      ]} />
      <Space wrap>{state.data.attachments.map(field => <Button key={field} href={
        "/api/v1/hr/onboarding-materials/" + intakeId + "/attachments/" + field + "/"
      }>{attachmentLabels[field]}</Button>)}</Space>
      {(() => {
        const shownReasons = new Set<string>();
        return (["contact", "education", "personal", "bank"] as const).map(category => {
          const access = state.data?.[`${category}_correction`];
          if (!access) return null;
          const reason = access.blocked_reason?.trim();
          const hideBlockedReason = Boolean(reason && shownReasons.has(reason));
          if (reason) shownReasons.add(reason);
          return <MaterialCorrection key={category + "-" + intakeId + "-" + access.version}
            category={category} intakeId={intakeId} access={access} deny={state.deny}
            hideBlockedReason={hideBlockedReason}
            reload={reload} onSaved={() => savedCategory(profileLabels[category])} />;
        });
      })()}
      {state.data.attachment_correction?.fields.map(field => <MaterialAttachmentCorrection
        key={field.key + "-" + field.version} intakeId={intakeId} field={field}
        blockedReason={state.data?.attachment_correction?.blocked_reason ?? ""}
        deny={state.deny} reload={reload} onSaved={() => savedCategory(attachmentLabels[field.key])} />)}
    </>}
  </Modal>;
}
