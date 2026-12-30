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
const titles = { REGISTER: "登记失败", REVIEW: "补交复盘" };
type Action = keyof typeof titles;
type Fields = Pick<Schema["TrialResultInput"], "failure_reason_code" | "responsibility_code" |
  "failure_description" | "evidence_text" | "evidence_url" | "material_url">;

const linkRules = [
  { type: "url" as const, message: "请输入有效的 HTTP(S) 链接" },
  { pattern: /^https?:\/\//i, message: "仅支持 HTTP(S) 链接" },
];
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
  const registration = mode === "REGISTER";
  const permitted = {
    REGISTER: trial.can_record_failure,
    REVIEW: trial.can_complete_retrospective && trial.failure_category === "INTERNAL_NEED_REVIEW",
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
      return api.recordTrialResult(trial.trial_id, {
        ...common, result: "FAILURE", failure_reason_code: values.failure_reason_code,
        responsibility_code: values.responsibility_code, failure_description: values.failure_description?.trim() ?? "",
        failure_reason: "", retrospective_content: "", lessons_learned: "", improvement_actions: "",
        evidence_text: isExternal ? values.evidence_text?.trim() ?? "" : "",
        evidence_url: isExternal ? values.evidence_url?.trim() ?? "" : "",
        material_url: !isExternal && trial.can_record_failure_review ? values.material_url?.trim() ?? "" : "",
      });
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
    {permitted.REVIEW && <Button type="primary" disabled={mutation.pending} onClick={() => open("REVIEW")}>补交复盘</Button>}
    <Modal open={!!mode} title={mode && titles[mode]} okText={mode && titles[mode]} cancelText="取消"
      confirmLoading={mutation.pending} okButtonProps={{ disabled: !mode || !permitted[mode] || (registration && missingOutput) }}
      onOk={() => form.submit()} onCancel={() => { if (!mutation.pending) setMode(undefined); }}
      destroyOnHidden>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Form form={form} layout="vertical" disabled={mutation.pending} onFinish={submit} clearOnDestroy>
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
            <Form.Item name="evidence_text" label="佐证说明">
              <Input.TextArea rows={2} maxLength={4000} />
            </Form.Item>
            <Form.Item name="evidence_url" label="佐证链接" validateFirst rules={linkRules}><Input maxLength={2000} /></Form.Item>
          </>}
        </>}
        {(mode === "REVIEW" || (registration && code && !isExternal && trial.can_record_failure_review)) &&
          <Form.Item name="material_url" label="复盘资料链接" validateFirst rules={mode === "REVIEW" ? [required, ...linkRules] : linkRules}>
            <Input maxLength={2000} />
          </Form.Item>}
      </Form>
    </Modal>
  </>;
}
