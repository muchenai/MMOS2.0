import { useRef, useState } from "react";
import { Alert, Button, Form, Input, Modal, Select, Tooltip } from "antd";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { api, type Schema } from "./api";
import type { useMutation } from "./useResource";

type Reason = { value: string; label: string; party: string };
const external: Reason[] = [
  { value: "CLIENT_INTERNAL_DECIDED", label: "客户内定标", party: "CLIENT" },
  { value: "CLIENT_CANCELLED", label: "客户取消需求", party: "CLIENT" },
  { value: "CLIENT_TARGET_PRICE_LOW", label: "客户目标价过低", party: "CLIENT" },
  { value: "CLIENT_RULE_SCOPE_CHANGE", label: "客户规则/范围重大变更", party: "CLIENT" },
  { value: "OTHER_EXTERNAL", label: "其他外部原因", party: "CLIENT" },
];
const internal: Reason[] = [
  { value: "SELF_QUALITY_FAIL", label: "质量未达标", party: "DELIVERY" },
  { value: "SELF_EFFICIENCY_DELAY", label: "效率不足或试标交付逾期", party: "DELIVERY" },
  { value: "SELF_PERSONNEL_MISMATCH", label: "人员能力不匹配", party: "HR_RECRUITMENT" },
  { value: "SELF_TOOL_TECH_FAILURE", label: "我方工具 / 平台 / 技术对接故障", party: "TECH_TOOL" },
  { value: "SELF_PM_COMM_RISK", label: "项目管理 / 客户沟通 / 风险应对不足", party: "DELIVERY" },
  { value: "OTHER_INTERNAL", label: "其他内部原因", party: "DELIVERY" },
];
const reasons = [{ label: "外部原因", options: external }, { label: "内部原因", options: internal }];
const parties = [
  { value: "CLIENT", label: "客户侧" },
  { value: "BUSINESS", label: "商务 / 客户增长侧" },
  { value: "DELIVERY", label: "项目交付侧（PM / 执行团队）" },
  { value: "HR_RECRUITMENT", label: "招聘 / 人力侧" },
  { value: "TECH_TOOL", label: "技术 / 工具侧" },
  { value: "JOINT", label: "多方共同责任" },
];
const titles = {
  REGISTER: "登记失败", RESUBMIT: "补证重提", REVIEW: "补交复盘",
  APPROVE: "确认外因", RETURN: "驳回外因", WITHDRAW: "撤回登记",
};
type Action = keyof typeof titles;
type Fields = Pick<Schema["TrialResultInput"], "failure_reason_code" | "responsibility_code" |
  "failure_description" | "evidence_text" | "evidence_url" | "material_url"> & { reason: string };

const linkRule = { pattern: /^https?:\/\/[^\s/]+/i, message: "请输入有效的 HTTP(S) 链接" };
const required = { required: true, whitespace: true, message: "请填写此项" };

export function TrialFailureActions({ trial, mutation, missingOutput, changed }: {
  trial: Pick<Schema["TrialOut"], "trial_id" | "version"> & Partial<Schema["TrialOut"]>;
  mutation: ReturnType<typeof useMutation>;
  missingOutput: boolean;
  changed: (result: Schema["TrialOut"]) => void;
}) {
  const [mode, setMode] = useState<Action>();
  const [form] = Form.useForm<Fields>();
  const code = Form.useWatch("failure_reason_code", form);
  const isExternal = external.some(option => option.value === code);
  const command = useRef<{ content: string; key: string } | null>(null);
  const registration = mode === "REGISTER" || mode === "RESUBMIT";
  const permitted = {
    REGISTER: trial.can_record_failure,
    RESUBMIT: trial.can_resubmit_failure,
    REVIEW: trial.can_complete_retrospective && trial.failure_category === "INTERNAL_NEED_REVIEW",
    APPROVE: trial.can_confirm_failure,
    RETURN: trial.can_confirm_failure,
    WITHDRAW: trial.can_withdraw_failure,
  };
  const open = (action: Action) => {
    mutation.reset();
    setMode(action);
  };
  const submit = (values: Fields) => {
    if (!mode || !permitted[mode] || mutation.pending || (registration && missingOutput)) return;
    const content = JSON.stringify([trial.trial_id, trial.version, mode, values]);
    if (command.current?.content !== content) command.current = { content, key: createIdempotencyKey() };
    const common = { version: trial.version, idempotency_key: command.current.key };
    void mutation.run(() => {
      if (mode === "REVIEW") {
        return api.completeTrialRetrospective(trial.trial_id, { ...common, material_url: values.material_url.trim() });
      }
      if (mode === "REGISTER" || mode === "RESUBMIT") {
        return api.recordTrialResult(trial.trial_id, {
          ...common, result: "FAILURE", failure_reason_code: values.failure_reason_code,
          responsibility_code: values.responsibility_code, failure_description: values.failure_description?.trim() ?? "",
          failure_reason: "", retrospective_content: "", lessons_learned: "", improvement_actions: "",
          evidence_text: isExternal ? values.evidence_text?.trim() ?? "" : "",
          evidence_url: isExternal ? values.evidence_url?.trim() ?? "" : "",
          material_url: !isExternal && trial.can_record_failure_review ? values.material_url?.trim() ?? "" : "",
        });
      }
      return api.trialFailureDecision(trial.trial_id, { ...common, decision: mode, reason: values.reason?.trim() ?? "" });
    }, result => { setMode(undefined); changed(result); });
  };
  const missingOutputTip = missingOutput ? "请先配置有效产出表后再登记试标结果" : undefined;
  return <>
    {permitted.REGISTER && (
      <Tooltip title={missingOutputTip}>
        <span style={{ display: "inline-block" }}>
          <Button danger disabled={missingOutput || mutation.pending} onClick={() => open("REGISTER")}>试标失败</Button>
        </span>
      </Tooltip>
    )}
    {permitted.RESUBMIT && (
      <Tooltip title={missingOutputTip}>
        <span style={{ display: "inline-block" }}>
          <Button type="primary" disabled={missingOutput || mutation.pending} onClick={() => open("RESUBMIT")}>补证重提</Button>
        </span>
      </Tooltip>
    )}
    {permitted.REVIEW && <Button type="primary" disabled={mutation.pending} onClick={() => open("REVIEW")}>补交复盘</Button>}
    {permitted.APPROVE && <Button type="primary" disabled={mutation.pending} onClick={() => open("APPROVE")}>确认外因</Button>}
    {permitted.RETURN && <Button danger disabled={mutation.pending} onClick={() => open("RETURN")}>驳回</Button>}
    {permitted.WITHDRAW && <Button disabled={mutation.pending} onClick={() => open("WITHDRAW")}>撤回登记</Button>}
    <Modal open={!!mode} title={mode && titles[mode]} okText={mode && titles[mode]} cancelText="取消"
      confirmLoading={mutation.pending} okButtonProps={{ disabled: !mode || !permitted[mode] || (registration && missingOutput) }}
      onOk={() => form.submit()} onCancel={() => { if (!mutation.pending) setMode(undefined); }}
      destroyOnHidden>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Form form={form} layout="vertical" disabled={mutation.pending} onFinish={submit} clearOnDestroy
        initialValues={mode === "RESUBMIT" ? { failure_reason_code: trial.failure_reason_code,
          responsibility_code: trial.responsibility_code, failure_description: trial.failure_description } : {}}>
        {registration && <>
          <Form.Item name="failure_reason_code" label="试标失败原因" rules={[required]}>
            <Select options={reasons} onChange={value => form.setFieldValue("responsibility_code",
              [...external, ...internal].find(item => item.value === value)?.party)} />
          </Form.Item>
          <Form.Item name="responsibility_code" label="责任方" rules={[required]}>
            <Select options={parties} />
          </Form.Item>
          <Form.Item name="failure_description" label="补充说明" rules={code?.startsWith("OTHER_") ? [required] : []}>
            <Input.TextArea maxLength={1000} rows={2} />
          </Form.Item>
          {isExternal && <>
            <Form.Item name="evidence_text" label="佐证说明" dependencies={["evidence_url"]} rules={[{
              validator: (_, value?: string) => mode === "RESUBMIT" && !value?.trim() && !form.getFieldValue("evidence_url")?.trim()
                ? Promise.reject(new Error("请补充佐证说明或链接")) : Promise.resolve(),
            }]}>
              <Input.TextArea rows={2} maxLength={4000} />
            </Form.Item>
            <Form.Item name="evidence_url" label="佐证链接" rules={[linkRule]}><Input maxLength={2000} /></Form.Item>
          </>}
        </>}
        {(mode === "REVIEW" || (registration && code && !isExternal && trial.can_record_failure_review)) &&
          <Form.Item name="material_url" label="复盘资料链接" rules={mode === "REVIEW" ? [required, linkRule] : [linkRule]}>
            <Input maxLength={2000} />
          </Form.Item>}
        {!registration && mode !== "REVIEW" && <Form.Item name="reason" label="处理意见" rules={mode === "RETURN" ? [required] : []}>
          <Input.TextArea maxLength={1000} rows={3} />
        </Form.Item>}
      </Form>
    </Modal>
  </>;
}
