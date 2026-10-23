import { Alert, Typography } from "antd";
import type { Schema } from "../projects/api";
import { quotationPolicyKinds, quotationPolicyModes } from "./policyLabels";

export function QuotationPolicyNotice({ policy, frozen = false }: { policy?: Schema["QuotationDecisionOut"] | null; frozen?: boolean }) {
  if (!policy) return null;
  return <div className="quotation-policy-notice">
    <Typography.Paragraph type="secondary">{`${frozen ? "提交时规则" : "本次报价规则"} · ${quotationPolicyKinds[policy.kind]} · ${quotationPolicyModes[policy.mode]} · ${policy.policy_version_id == null ? "系统默认规则" : `版本 #${policy.policy_version_id}`}`}{frozen ? "；保留提交时的处理方式。" : policy.direct ? "；具备独立免审权限，可直接生效。" : "；由其他合格审核人处理，通过后生效。"}</Typography.Paragraph>
    {policy.blocked_reason && <Alert type="warning" showIcon title={policy.blocked_reason} />}
  </div>;
}
