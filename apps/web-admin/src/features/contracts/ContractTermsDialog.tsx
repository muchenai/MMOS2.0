import { useState } from "react";
import { Alert, Form, Input, Modal, Select } from "antd";
import { hrApi, type ContractTermsInput, type LocalOnboardingContractRow } from "../hr/api";
import { useMutation } from "../projects/useResource";

export function ContractTermsDialog({ onboardingId, execution, termination, close, saved }: {
  onboardingId: number;
  execution: NonNullable<LocalOnboardingContractRow["execution"]>;
  termination: boolean;
  close: () => void;
  saved: () => void;
}) {
  const [term, setTerm] = useState<ContractTermsInput["term_type"]>(execution.term_type ?? "fixed");
  const [starts, setStarts] = useState(execution.starts_on ?? "");
  const [ends, setEnds] = useState(execution.ends_on ?? "");
  const [reason, setReason] = useState("");
  const [effective, setEffective] = useState("");
  const [revision] = useState(execution.revision);
  const save = useMutation();
  const valid = Boolean(reason.trim() && (termination
    ? effective && effective >= starts && (!ends || effective <= ends)
    : starts && (term === "open_ended" || (ends && ends >= starts))));

  return <Modal open title={termination ? "登记提前终止" : "核对合同期限"}
    okText={termination ? "保存终止" : "保存期限"} confirmLoading={save.pending}
    okButtonProps={{ disabled: !valid }} onCancel={() => { if (!save.pending) close(); }}
    onOk={() => {
      if (valid && termination) {
        void save.run(() => hrApi.recordOnboardingContractTermination(onboardingId, {
          effective_on: effective, expected_revision: revision, reason: reason.trim(),
        }), saved);
      } else if (valid) {
        void save.run(() => hrApi.recordOnboardingContractTerms(onboardingId, {
          term_type: term, starts_on: starts, ends_on: term === "fixed" ? ends : null,
          expected_revision: revision, reason: reason.trim(),
        }), saved);
      }
    }}>
    {save.error && <Alert type="error" title={save.error.message} />}
    <Form layout="vertical" disabled={save.pending}>
      {termination ? <Form.Item label="终止生效日期">
        <Input aria-label="终止生效日期" type="date" min={starts} max={ends || undefined}
          value={effective} onChange={event => setEffective(event.target.value)} />
      </Form.Item> : <>
      <Form.Item label="期限类型">
        <Select aria-label="期限类型" value={term} onChange={setTerm} options={[
          { value: "fixed", label: "固定期限" }, { value: "open_ended", label: "无固定期限" },
        ]} />
      </Form.Item>
      <Form.Item label="开始日期">
        <Input aria-label="开始日期" type="date" value={starts} onChange={event => setStarts(event.target.value)} />
      </Form.Item>
      {term === "fixed" && <Form.Item label="截止日期">
        <Input aria-label="截止日期" type="date" min={starts} value={ends} onChange={event => setEnds(event.target.value)} />
      </Form.Item>}
      </>}
      <Form.Item label={termination ? "终止材料或业务依据" : "原件核对依据"}>
        <Input.TextArea aria-label={termination ? "终止材料或业务依据" : "原件核对依据"} value={reason} maxLength={200} onChange={event => setReason(event.target.value)} />
      </Form.Item>
    </Form>
  </Modal>;
}
