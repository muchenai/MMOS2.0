import { useState } from "react";
import { Alert, DatePicker, Form, Input, Modal, Select } from "antd";
import dayjs from "dayjs";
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
        <DatePicker
          aria-label="终止生效日期"
          style={{ width: "100%" }}
          format="YYYY-MM-DD"
          value={effective ? dayjs(effective) : null}
          disabledDate={d =>
            Boolean(
              (starts && d.isBefore(dayjs(starts), "day")) ||
                (ends && d.isAfter(dayjs(ends), "day")),
            )
          }
          onChange={d => setEffective(d ? d.format("YYYY-MM-DD") : "")}
        />
      </Form.Item> : <>
      <Form.Item label="期限类型">
        <Select aria-label="期限类型" value={term} onChange={setTerm} options={[
          { value: "fixed", label: "固定期限" }, { value: "open_ended", label: "无固定期限" },
        ]} />
      </Form.Item>
      <Form.Item label="开始日期">
        <DatePicker
          aria-label="开始日期"
          style={{ width: "100%" }}
          format="YYYY-MM-DD"
          value={starts ? dayjs(starts) : null}
          onChange={d => setStarts(d ? d.format("YYYY-MM-DD") : "")}
        />
      </Form.Item>
      {term === "fixed" && <Form.Item label="截止日期">
        <DatePicker
          aria-label="截止日期"
          style={{ width: "100%" }}
          format="YYYY-MM-DD"
          value={ends ? dayjs(ends) : null}
          disabledDate={d => Boolean(starts && d.isBefore(dayjs(starts), "day"))}
          onChange={d => setEnds(d ? d.format("YYYY-MM-DD") : "")}
        />
      </Form.Item>}
      </>}
      <Form.Item label={termination ? "终止材料或业务依据" : "原件核对依据"}>
        <Input.TextArea aria-label={termination ? "终止材料或业务依据" : "原件核对依据"} value={reason} maxLength={200} onChange={event => setReason(event.target.value)} />
      </Form.Item>
    </Form>
  </Modal>;
}
