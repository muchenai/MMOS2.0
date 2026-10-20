import { useCallback, useState } from "react";
import { Alert, App, Button, Form, Modal, Space, Typography } from "antd";
import { TeamOutlined } from "@ant-design/icons";
import { api, ApiError, type OptionKind, type Project, type Query, type Schema } from "../api";
import { RemoteSelect } from "../RemoteSelect";
import { useMutation } from "../useResource";

const roles = [
  ["pa", "PA"], ["qa_lead", "QA 负责人"], ["deputy_pm", "代理 PM"], ["mentor_pm", "带教 PM"],
] as const;
type Props = { project: Project; onChanged: () => void; onDenied: (error: Error) => void };

export function ProjectPersonnelEditor({ project, onChanged, onDenied }: Props) {
  const [open, setOpen] = useState(false);
  const { message } = App.useApp();
  const reload = () => { setOpen(false); onChanged(); };
  return <>
    <div className="pd-section-heading">
      <Typography.Text type="secondary">维护 PA、QA 负责人及其他项目角色</Typography.Text>
      <Button icon={<TeamOutlined aria-hidden />} onClick={() => setOpen(true)}>配置项目人员</Button>
    </div>
    {open && <PersonnelModal project={project} onDenied={onDenied} onCancel={() => setOpen(false)} onReload={reload} onSaved={() => {
      void message.success("项目人员配置已保存");
      reload();
    }} />}
  </>;
}

function PersonnelModal({ project, onDenied, onSaved, onCancel, onReload }: Omit<Props, "onChanged"> & { onSaved: () => void; onCancel: () => void; onReload: () => void }) {
  const mutation = useMutation(onDenied);
  const conflict = mutation.error instanceof ApiError && mutation.error.status === 409;
  const loadPeople = useCallback((_kind: OptionKind, query: Query, signal: AbortSignal) =>
    api.projectPeople(project.project_id, query, signal), [project.project_id]);
  return <Modal open title="配置项目人员" footer={null} width={640} onCancel={onCancel}
    closable={!mutation.pending} keyboard={!mutation.pending} mask={{ closable: !mutation.pending }}>
    <Typography.Paragraph type="secondary">{project.project_code} · {project.project_name}</Typography.Paragraph>
    <Form layout="vertical" disabled={mutation.pending} initialValues={Object.fromEntries(roles.map(([role]) => [`${role}_id`, project[`${role}_id`] ?? undefined]))}
      onFinish={(values: Record<string, number | undefined>) => {
        const changes: Partial<Schema["ProjectUpdate"]> = {};
        for (const [role] of roles) {
          const key = `${role}_id` as const;
          const value = values[key] ?? null;
          if (value !== (project[key] ?? null)) changes[key] = value;
        }
        if (!Object.keys(changes).length) { onCancel(); return; }
        void mutation.run(() => api.update(project.project_id, { ...changes, version: project.version }), onSaved);
      }}>
      <div className="requirement-fields-grid">
        {roles.map(([role, label]) => <Form.Item key={role} name={`${role}_id`} label={label}>
          <RemoteSelect kind="people" initialLabel={project[`${role}_name`]} loadOptions={loadPeople} />
        </Form.Item>)}
      </div>
      {mutation.error && <Alert type="error" showIcon title={mutation.error.message} action={conflict && <Button onClick={onReload}>重新加载项目</Button>} />}
      <Space>
        <Button type="primary" htmlType="submit" loading={mutation.pending} disabled={conflict}>保存人员配置</Button>
        <Button onClick={onCancel} disabled={mutation.pending}>取消</Button>
      </Space>
    </Form>
  </Modal>;
}
