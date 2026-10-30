import { useCallback, useRef, useState } from "react";
import { Alert, Button, Form, Input, Space } from "antd";
import { api, type Project, type Schema, type OptionKind, type Query } from "./api";
import { FieldInputs } from "./Fields";
import { pickFields, progressFields, projectFields, type Field } from "./fieldDefinitions";
import { RemoteSelect } from "./RemoteSelect";
import { RemoteMultiSelect } from "./RemoteMultiSelect";
import { applicationBusinessValues, applicationRoleChanges, applicationRoleFields } from "./applicationFieldDefinitions";
import { useMutation } from "./useResource";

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
  const basics: Field[] = [
    ...projectFields.filter((field) => field.name !== "purpose"),
    { name: "terminal", label: "终端", max: 200 },
    { name: "customer_manager", label: "客户经理", max: 200 },
    { name: "project_tag", label: "项目标签", max: 1000 },
    { name: "risk_level", label: "风险等级", kind: "select", options: [
      { value: "LOW", label: "低" }, { value: "MEDIUM", label: "中" }, { value: "HIGH", label: "高" },
    ] },
  ];
  const fields = [...basics, ...(allowProgress ? progressFields : [])];
  const changesFor = (values: Record<string, unknown>) => {
    const submitted = pickFields(fields, values);
    const original = pickFields(fields, project);
    return { ...Object.fromEntries(Object.entries(submitted).filter(([key, value]) => value !== original[key])), ...applicationRoleChanges(values, project) };
  };
  const loadPeople = useCallback((_kind: OptionKind, query: Query, signal: AbortSignal) =>
    api.projectPeople(project.project_id, query, signal), [project.project_id]);
  return (
    <Form
      layout="vertical"
      initialValues={{ ...project, ...applicationBusinessValues(project) }}
      onValuesChange={(_, values: Record<string, unknown>) => setDirty(Object.keys(changesFor(values)).length > 0)}
      onFinish={(values: Record<string, unknown>) => {
        const changed = changesFor(values);
        if (!Object.keys(changed).length) return;
        void mutation.run(() => api.update(project.project_id, { ...changed, version: project.version }), onSaved);
      }}
    >
      <div className="requirement-fields-grid">
      <FieldInputs fields={fields} compact />
      {applicationRoleFields.map(({ name, snapshot: role, label, multiple }) => <Form.Item key={role} name={name} label={label}>
        {multiple ? <RemoteMultiSelect initialPeople={project[`${role}_people`]} loadOptions={loadPeople} /> : <RemoteSelect kind="people" initialLabel={project[`${role}_name`]} loadOptions={loadPeople} />}
      </Form.Item>)}
      </div>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Space>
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
        <Button onClick={onCancel} disabled={mutation.pending}>
          取消编辑
        </Button>
      </Space>
    </Form>
  );
}
export function ProjectAction({
  project,
  action,
  onSaved,
  onDenied,
  onCancel,
}: {
  project: Project;
  action: "reassign" | "void";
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
            action === "reassign"
              ? api.reassign(project.project_id, {
                  ...values,
                  version: project.version,
                })
              : api.void(project.project_id, {
                  reason: values.reason,
                  version: project.version,
                }),
          onSaved,
        )
      }
    >
      <Alert
        type="warning"
        title={
          action === "reassign"
            ? "改派后原 PM 将失去项目访问权限。"
            : "作废后编号与历史保留，不能恢复；存在有效子项目或下游业务时不可作废。"
        }
      />
      {action === "reassign" && (
        <Form.Item
          name="pm_id"
          label="新 PM"
          rules={[{ required: true, message: "请选择新 PM" }]}
        >
          <RemoteSelect kind="people" />
        </Form.Item>
      )}
      <Form.Item
        name="reason"
        label={action === "reassign" ? "改派原因" : "作废原因"}
        rules={[{ required: true, whitespace: true, message: "请填写原因" }]}
      >
        <Input.TextArea showCount rows={3} maxLength={1000} />
      </Form.Item>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Space>
        <Button
          type="primary"
          danger={action === "void"}
          htmlType="submit"
          loading={mutation.pending}
          disabled={
            !!mutation.error &&
            "status" in mutation.error &&
            mutation.error.status === 409
          }
        >
          {action === "reassign" ? "确认改派" : "确认作废"}
        </Button>
        <Button onClick={onCancel} disabled={mutation.pending}>
          取消操作
        </Button>
      </Space>
    </Form>
  );
}
export function ProjectCreate({
  onCreated,
}: {
  onCreated: (project: Project) => void;
}) {
  const mutation = useMutation();
  const attempt = useRef<{ content: string; key: string } | null>(null);
  return (
    <Form
      layout="vertical"
      onFinish={(values: Omit<Schema["ProjectCreate"], "idempotency_key">) => {
        const content = JSON.stringify(values);
        if (!attempt.current || attempt.current.content !== content)
          attempt.current = { content, key: crypto.randomUUID() };
        const key = attempt.current.key;
        void mutation.run(
          () => api.create({ ...values, idempotency_key: key }),
          onCreated,
        );
      }}
    >
      <Alert
        type="info"
        title="项目编号由系统生成，无需审批，创建后为待试标。客户、业务类型与密级从需求带入；密级仅作标记。"
      />
      <Form.Item
        name="requirement_id"
        label="来源需求"
        rules={[{ required: true, message: "请选择来源需求" }]}
      >
        <RemoteSelect kind="requirements" />
      </Form.Item>
      <FieldInputs fields={[projectFields[1], projectFields[0]]} />
      <Form.Item
        name="pm_id"
        label="项目 PM"
        rules={[{ required: true, message: "请选择项目 PM" }]}
      >
        <RemoteSelect kind="people" />
      </Form.Item>
      <Form.Item name="parent_id" label="父项目">
        <RemoteSelect kind="parents" />
      </Form.Item>
      <FieldInputs fields={[...projectFields.slice(4), ...progressFields]} />
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Button type="primary" htmlType="submit" loading={mutation.pending}>
        创建项目
      </Button>
    </Form>
  );
}
