import { useCallback, useState } from "react";
import { Alert, App, Button, Checkbox, Flex, Modal, Segmented, Select, Table, Tag } from "antd";
import { api, ApiError } from "../api";
import { ResourceState } from "../ResourceState";
import { useMutation, useResource } from "../useResource";
import { PERMISSIONS_CHANGED_EVENT } from "../permissions";
import { DefaultPolicyCopy } from "./DefaultPolicyCopy";

type Policy = Awaited<ReturnType<typeof api.projectMemberPermissions>>;
type Action = Policy["actions"][number];
type Member = Policy["members"][number];
type Role = "PA" | "QA";
type Draft = { defaults: Record<Role, string[]>; members: { person_id: number; overrides: Record<string, boolean> }[] };

function initialDraft(policy: Policy): Draft {
  return {
    defaults: { PA: [...(policy.defaults.PA ?? [])], QA: [...(policy.defaults.QA ?? [])] },
    members: policy.members.map(({ person_id, overrides }) => ({ person_id, overrides: { ...overrides } })),
  };
}

function eligible(action: Action, roles: string[]) {
  return action.delegable && ((roles.includes("PA") && action.pa_allowed) || (roles.includes("QA") && action.qa_allowed));
}

function selected(draft: Draft, member: Member, action: Action) {
  if (member.blocked.includes(action.key)) return false;
  if (action.key === "project_read") return true;
  if (!eligible(action, member.roles)) return false;
  const overrides = draft.members.find(row => row.person_id === member.person_id)?.overrides;
  return overrides?.[action.key] ?? member.roles.some(role => draft.defaults[role as Role]?.includes(action.key));
}

function accessSource(draft: Draft, member: Member, action: Action) {
  const blocked = member.blocked.includes(action.key);
  const local = selected(draft, member, action);
  if (action.kind === "write") return blocked ? "项目已禁止" : local ? "项目已授权" : "项目未授权";
  const sources = [];
  if (blocked) sources.push("项目已禁止");
  else if (local) sources.push("项目");
  if (member.independent.includes(action.key)) sources.push("独立授权");
  return sources.join("、") || "无";
}

function PermissionForm({ policy, projectId, pmId, onClose, reload }: { policy: Policy; projectId: number; pmId: number; onClose: () => void; reload: () => void }) {
  const [draft, setDraft] = useState(() => initialDraft(policy));
  const [mode, setMode] = useState<"defaults" | "person">("defaults");
  const [memberId, setMemberId] = useState(policy.members[0]?.person_id);
  const mutation = useMutation();
  const { message } = App.useApp();
  const member = policy.members.find(row => row.person_id === memberId);
  const changes = policy.members.map(person => ({
    person,
    actions: policy.actions.filter(action => selected(draft, person, action) !== person.effective.includes(action.key)),
  })).filter(change => change.actions.length);
  const dirty = JSON.stringify(draft) !== JSON.stringify(initialDraft(policy));

  function toggleDefault(role: Role, key: string, checked: boolean) {
    setDraft(previous => {
      const keys = new Set(previous.defaults[role]);
      if (checked) keys.add(key);
      else keys.delete(key);
      const ordered = policy.actions.filter(action => keys.has(action.key)).map(action => action.key);
      return { ...previous, defaults: { ...previous.defaults, [role]: ordered } };
    });
  }
  function override(personId: number, key: string, value: "inherit" | "allow" | "deny") {
    setDraft(previous => ({ ...previous, members: previous.members.map(row => {
      if (row.person_id !== personId) return row;
      const overrides = { ...row.overrides };
      if (value === "inherit") delete overrides[key];
      else overrides[key] = value === "allow";
      return { ...row, overrides };
    }) }));
  }

  const roleColumn = (role: Role) => ({
    title: role, key: role, width: 82,
    render: (_: unknown, action: Action) => <Checkbox aria-label={role + " " + action.label}
      checked={draft.defaults[role].includes(action.key)}
      disabled={action.key === "project_read" || (!eligible(action, [role]) && !draft.defaults[role].includes(action.key)) || (role === "QA" && action.kind !== "read")}
      onChange={event => toggleDefault(role, action.key, event.target.checked)} />,
  });
  const memberColumn = {
    title: "成员设置", key: "setting", width: 112,
    render: (_: unknown, action: Action) => {
      if (!member) return "—";
      const value = draft.members.find(row => row.person_id === member.person_id)?.overrides[action.key];
      return <Select<"inherit" | "allow" | "deny"> aria-label={member.name + " " + action.label} value={value === undefined ? "inherit" : value ? "allow" : "deny"}
        disabled={action.key === "project_read" || (!eligible(action, member.roles) || member.blocked.includes(action.key)) && value === undefined}
        options={[{ value: "inherit", label: "沿用默认" }, { value: "allow", label: "单独开启", disabled: !eligible(action, member.roles) || member.blocked.includes(action.key) }, { value: "deny", label: "单独关闭" }]}
        onChange={next => override(member.person_id, action.key, next)} />;
    },
  };
  const revoked = mutation.error instanceof ApiError && [401, 403, 404].includes(mutation.error.status);
  if (revoked) return <Alert type="error" title={mutation.error?.message} />;
  return <Flex vertical gap={12}>
    <Flex gap={8} wrap align="center">
      <Segmented value={mode} options={[{ label: "角色默认", value: "defaults" }, { label: "成员权限", value: "person" }]} onChange={setMode} />
      {mode === "defaults" && <DefaultPolicyCopy projectId={projectId} pmId={pmId} actions={policy.actions} disabled={mutation.pending}
        onCopy={defaults => setDraft(previous => ({ ...previous, defaults }))} />}
      {mode === "person" && <Select aria-label="选择成员" showSearch optionFilterProp="label" value={memberId} style={{ minWidth: 180 }}
        options={policy.members.map(person => ({ value: person.person_id, label: person.name + " · " + person.roles.join("/") }))} onChange={setMemberId} />}
    </Flex>
    {mode === "person" && !member ? <span>暂无项目成员</span> : <Table<Action> rowKey="key" pagination={false} size="small" dataSource={policy.actions}
      columns={[{ title: "权限", dataIndex: "label", key: "label" }, ...(mode === "defaults" ? [roleColumn("PA"), roleColumn("QA")] : [memberColumn, {
        title: "生效来源", key: "effective", render: (_: unknown, action: Action) => member && accessSource(draft, member, action),
      }])]} />}
    {dirty && changes.length > 0 && <div aria-label="影响成员"><strong>影响成员</strong>{changes.map(({person, actions}) =>
      <div key={person.person_id}>{person.name} {actions.map(action => <Tag key={action.key}>{selected(draft, person, action) ? "开启" : "关闭"}{action.label}</Tag>)}</div>)}</div>}
    {mutation.error && <Alert type="error" title={mutation.error.message} action={mutation.error instanceof ApiError && mutation.error.status === 409 ? <Button size="small" onClick={reload}>重新加载</Button> : undefined} />}
    <Flex justify="end" gap={8}><Button disabled={mutation.pending} onClick={onClose}>取消</Button><Button type="primary" loading={mutation.pending}
      disabled={!dirty || (mutation.error instanceof ApiError && mutation.error.status === 409)}
      onClick={() => void mutation.run(() => api.saveProjectMemberPermissions(projectId, { version: policy.version, ...draft }), () => {
        void message.success("权限已保存"); onClose(); window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT));
      })}>保存</Button></Flex>
  </Flex>;
}

function PolicyLoader({ projectId, pmId, onClose }: { projectId: number; pmId: number; onClose: () => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => api.projectMemberPermissions(projectId, signal), [projectId]), { refreshOnPermissionsChanged: true });
  return state.data ? <PermissionForm key={state.data.version} policy={state.data} projectId={projectId} pmId={pmId} onClose={onClose} reload={state.reload} /> : <ResourceState error={state.error} reload={state.reload} />;
}

export function ProjectMemberPermissions({ projectId, pmId }: { projectId: number; pmId: number }) {
  const [open, setOpen] = useState(false);
  return <><Button onClick={() => setOpen(true)}>权限设置</Button>
    <Modal title="项目成员权限" open={open} destroyOnHidden footer={null} width={740} onCancel={() => setOpen(false)}>
      {open && <PolicyLoader key={projectId} projectId={projectId} pmId={pmId} onClose={() => setOpen(false)} />}
    </Modal></>;
}
