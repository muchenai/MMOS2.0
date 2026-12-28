import { useCallback, useState } from "react";
import { Alert, Form, Input, Modal, Select } from "antd";
import { useMutation, useResource } from "../projects/useResource";
import { hrApi, type LocalTrainingRow, type TrainingScopeInput } from "./api";
import { needsTrainingScopeVerification } from "./candidateSourceLabels";

export function TrainingScopeDialog({ candidate, expectedVersion, close, saved }: {
  candidate: LocalTrainingRow & { source_issues?: string[] };
  expectedVersion?: string | null;
  close: () => void;
  saved: () => void;
}) {
  const [version] = useState(expectedVersion);
  const [kind, setKind] = useState<TrainingScopeInput["kind"]>(candidate.training_department_id ? "department" : "project");
  const [search, setSearch] = useState("");
  const [target, setTarget] = useState<number>();
  const [reason, setReason] = useState("");
  const readOptions = useCallback(
    (signal: AbortSignal) => hrApi.trainingScopeOptions(kind, search, signal),
    [kind, search],
  );
  const options = useResource(readOptions, { refreshOnPermissionsChanged: true });
  const save = useMutation(options.deny);

  const scopeActionTitle = needsTrainingScopeVerification(candidate) ? "核对培训归属" : "修改培训归属";

  return <Modal open title={scopeActionTitle} okText="保存归属" confirmLoading={save.pending}
    okButtonProps={{ disabled: target === undefined || !reason.trim() || Boolean(options.error) }}
    onCancel={() => { if (!save.pending) close(); }}
    onOk={() => {
      if (target !== undefined && reason.trim()) {
        void save.run(() => hrApi.assignTrainingScope(candidate.id, {
          kind, target_id: target, reason: reason.trim(),
          ...(version ? { expected_version: version } : {}),
        }), saved);
      }
    }}>
    {(options.error || save.error) && <Alert type="error" title={save.error?.message ?? "无法读取归属选项"} />}
    <Form layout="vertical">
      <Form.Item label="归属类型">
        <Select aria-label="归属类型" value={kind} disabled={save.pending} options={[
          { value: "project", label: "项目" }, { value: "department", label: "职能部门" },
        ]} onChange={value => { setKind(value); setSearch(""); setTarget(undefined); }} />
      </Form.Item>
      <Form.Item label={kind === "project" ? "项目" : "职能部门"}>
        <Select aria-label="培训归属" showSearch={{ filterOption: false, onSearch: setSearch }}
          value={target} disabled={save.pending} loading={options.loading}
          placeholder="输入名称或编号搜索" onChange={setTarget}
          options={options.loading ? [] : options.data?.map(item => ({ value: item.id, label: item.label }))} />
      </Form.Item>
      <Form.Item label="核对依据">
        <Input.TextArea aria-label="核对依据" maxLength={200} value={reason} disabled={save.pending}
          placeholder="请填写核对依据（例如：已与项目经理/招聘负责人核实培训归属）"
          onChange={event => setReason(event.target.value)} />
      </Form.Item>
    </Form>
  </Modal>;
}
