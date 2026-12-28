import { reasonTextAreaProps } from "@mmos/ui";
import { useCallback, useState } from "react";
import { Alert, Button, Form, Input } from "antd";
import { api, type Project, type OptionKind, type Query } from "./api";
import { FieldInputs } from "./Fields";
import { pickFields, progressFields, projectFields, type Field } from "./fieldDefinitions";
import { RemoteSelect } from "./RemoteSelect";
import { RemoteMultiSelect } from "./RemoteMultiSelect";
import { applicationBusinessValues, applicationRoleChanges, applicationRoleFields } from "./applicationFieldDefinitions";
import { useMutation } from "./useResource";
import {
  QUOTED_EFFICIENCY_ERROR, QUOTED_EFFICIENCY_LABEL, QUOTED_EFFICIENCY_PLACEHOLDER, QUOTED_EFFICIENCY_UNIT,
  formatQuotedEfficiency, isValidQuotedEfficiency, quotedEfficiencyInput, quotedEfficiencyText, sameQuotedEfficiency,
} from "../../shared/presentation/quotedEfficiency";

export function ProjectEdit({
  project,
  allowProgress = true,
  onSaved,
  onDenied,
  onCancel,
}: {
  project: Project;
  allowProgress?: boolean;
  onSaved: () => void;
  onDenied: (error: Error) => void;
  onCancel: () => void;
}) {
  const mutation = useMutation(onDenied);
  const [dirty, setDirty] = useState(false);
  const [dateError, setDateError] = useState("");
  const basics: Field[] = [
    ...projectFields.filter((field) => field.name !== "purpose"),
    { name: "terminal", label: "终端", max: 200 },
    { name: "project_tag", label: "项目标签", max: 1000 },
    { name: "risk_level", label: "风险等级", kind: "select", options: [
      { value: "LOW", label: "低" }, { value: "MEDIUM", label: "中" }, { value: "HIGH", label: "高" },
    ] },
  ];
  const originalValues = pickFields(basics, project);
  const canEdit = (key: string) => !project.editable_fields || project.editable_fields.includes(key);
  const fields = [...basics, ...(allowProgress ? progressFields : [])].filter(field => canEdit(field.name));
  // 报价人效 exists only for 计件 projects and is editable only when the server lists it (PMO).
  const efficiencyVisible = Boolean(project.quoted_efficiency_visible);
  const efficiencyEditable = efficiencyVisible && Boolean(project.editable_fields?.includes("quoted_efficiency"));
  const changesFor = (values: Record<string, unknown>) => {
    const submitted = pickFields(fields, values);
    const original = pickFields(fields, project);
    const efficiency = efficiencyEditable && !sameQuotedEfficiency(values.quoted_efficiency, project.quoted_efficiency)
      ? { quoted_efficiency: quotedEfficiencyInput(values.quoted_efficiency) } : {};
    return { ...Object.fromEntries(Object.entries(submitted).filter(([key, value]) => value !== original[key])), ...efficiency, ...(canEdit("pa_ids") ? applicationRoleChanges(values, project) : {}) };
  };
  const loadPeople = useCallback((_kind: OptionKind, query: Query, signal: AbortSignal) =>
    api.projectPeople(project.project_id, query, signal), [project.project_id]);
  return (
    <Form
      layout="vertical"
      initialValues={{ ...project, ...applicationBusinessValues(project), quoted_efficiency: formatQuotedEfficiency(project.quoted_efficiency) ?? "" }}
      onValuesChange={(_, values: Record<string, unknown>) => {
        setDirty(Object.keys(changesFor(values)).length > 0);
        setDateError("");
      }}
      onFinish={(values: Record<string, unknown>) => {
        const changed = changesFor(values);
        if (!Object.keys(changed).length) return;
        const start = typeof values.started_on === "string" && values.started_on ? values.started_on : null;
        const end = typeof values.ended_on === "string" && values.ended_on ? values.ended_on : null;
        if (("started_on" in changed || "ended_on" in changed) && start && end && end < start) {
          setDateError("结束日期不能早于开始日期");
          return;
        }
        setDateError("");
        void mutation.run(() => api.update(project.project_id, { ...changed, version: project.version }), onSaved);
      }}
    >
      <div className="requirement-fields-grid">
      {basics.filter(field => !canEdit(field.name)).map(field => <Form.Item key={field.name} label={field.label}>
        <Input readOnly value={field.options?.find(option => option.value === originalValues[field.name])?.label ?? String(originalValues[field.name] ?? "—")} />
      </Form.Item>)}
      <FieldInputs fields={fields} compact />
      {efficiencyEditable
        ? <Form.Item name="quoted_efficiency" label={QUOTED_EFFICIENCY_LABEL} extra={QUOTED_EFFICIENCY_UNIT} rules={[{ validator: (_, value: unknown) => isValidQuotedEfficiency(value) ? Promise.resolve() : Promise.reject(new Error(QUOTED_EFFICIENCY_ERROR)) }]}>
          <Input allowClear inputMode="decimal" maxLength={20} placeholder={QUOTED_EFFICIENCY_PLACEHOLDER} />
        </Form.Item>
        : efficiencyVisible && <Form.Item label={QUOTED_EFFICIENCY_LABEL}><Input readOnly value={quotedEfficiencyText(project.quoted_efficiency)} /></Form.Item>}
      {canEdit("pa_ids") && applicationRoleFields.map(({ name, snapshot: role, label, multiple }) => <Form.Item key={role} name={name} label={label}>
        {multiple ? <RemoteMultiSelect initialPeople={project[`${role}_people`]} loadOptions={loadPeople} /> : <RemoteSelect kind="people" initialLabel={project[`${role}_name`]} loadOptions={loadPeople} />}
      </Form.Item>)}
      </div>
      {(dateError || mutation.error) && <Alert type="error" title={dateError || mutation.error?.message} style={{ marginBottom: 16 }} />}
      <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 16 }}>
        <Button onClick={onCancel} disabled={mutation.pending}>
          取消编辑
        </Button>
        <Button
          htmlType="submit"
          type="primary"
          loading={mutation.pending}
          disabled={
            !dirty || (!!mutation.error &&
            "status" in mutation.error &&
            mutation.error.status === 409)
          }
        >
          保存项目
        </Button>
      </div>
    </Form>
  );
}
export function ProjectAction({
  project,
  onSaved,
  onDenied,
  onCancel,
}: {
  project: Project;
  onSaved: () => void;
  onDenied: (error: Error) => void;
  onCancel: () => void;
}) {
  const mutation = useMutation(onDenied);
  return (
    <Form
      layout="vertical"
      onFinish={(values: { pm_id: number; reason: string }) =>
        void mutation.run(
          () =>
            api.reassign(project.project_id, {
              ...values,
              version: project.version,
            }),
          onSaved,
        )
      }
    >
      <Alert
        type="warning"
        title={
          "改派后原 PM 将失去项目访问权限。"
        }
      />
      <Form.Item
        name="pm_id"
        label="新 PM"
        rules={[{ required: true, message: "请选择新 PM" }]}
      >
        <RemoteSelect kind="people" />
      </Form.Item>
      <Form.Item
        name="reason"
        label="改派原因"
        rules={[{ required: true, whitespace: true, message: "请填写原因" }]}
      >
        <Input.TextArea rows={3} {...reasonTextAreaProps} />
      </Form.Item>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 16 }}>
        <Button onClick={onCancel} disabled={mutation.pending}>
          取消操作
        </Button>
        <Button
          type="primary"
          htmlType="submit"
          loading={mutation.pending}
          disabled={
            !!mutation.error &&
            "status" in mutation.error &&
            mutation.error.status === 409
          }
        >
          确认改派
        </Button>
      </div>
    </Form>
  );
}
