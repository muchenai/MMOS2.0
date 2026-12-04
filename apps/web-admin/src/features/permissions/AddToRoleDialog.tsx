import { useState } from "react";
import { Alert, Button, Checkbox, Form, Modal, Select, Space, Typography } from "antd";
import type { State } from "./api";
import type { CatalogPermission } from "./permissionCatalog";
import { missingDependencies, syncableBindings } from "./permissionLocator";

type Role = State["roles"][number];

// Step one of granting from the locator; the existing role editor then syncs scopes, previews and saves.
export function AddToRoleDialog({ permission, data, onCancel, onNext }: {
  permission: CatalogPermission; data: State; onCancel: () => void;
  onNext: (role: Role, permissionCodes: string[]) => void;
}) {
  const [roleId, setRoleId] = useState<number>();
  const [picked, setPicked] = useState<string[]>([]);
  const role = data.roles.find(item => item.id === roleId);
  const prerequisites = role ? missingDependencies(permission.code, new Set(role.permission_codes), data.catalog) : { addable: [], readOnly: [] };
  const syncable = role ? syncableBindings(role.id, data).length : 0;
  const skipped = prerequisites.addable.filter(item => !picked.includes(item.code));
  const toggle = (code: string, checked: boolean) => setPicked(value => checked ? [...value, code] : value.filter(item => item !== code));
  return <Modal open title="加入角色" width={640} onCancel={onCancel} destroyOnHidden footer={<Space>
    <Button aria-label="取消" onClick={onCancel}>取消</Button>
    <Button type="primary" disabled={!role} onClick={() => role && onNext(role, [...role.permission_codes, permission.code, ...picked])}>下一步：同步范围并预览</Button>
  </Space>}>
    <Form layout="vertical">
      <Typography.Paragraph>将「<Typography.Text strong>{permission.name}</Typography.Text>」加入一个角色。保存前会先预览受影响的人员。</Typography.Paragraph>
      <Form.Item label="选择角色" required>
        <Select aria-label="选择角色" showSearch={{ optionFilterProp: "label" }} placeholder="搜索并选择角色" value={roleId}
          onChange={(value: number) => { setRoleId(value); setPicked([]); }}
          options={data.roles.map(item => {
            const contains = item.permission_codes.includes(permission.code);
            return { value: item.id, disabled: contains, label: `${item.name}${contains ? "（已包含）" : item.is_active ? "" : "（已停用，启用前不生效）"}` };
          })} />
      </Form.Item>
      {role && <Space orientation="vertical" style={{ width: "100%" }}>
        {prerequisites.addable.length > 0 && <section aria-label="前置权限">
          <Space style={{ width: "100%", justifyContent: "space-between" }}>
            <Typography.Text strong>该角色还缺少以下前置权限</Typography.Text>
            <Button size="small" onClick={() => setPicked(prerequisites.addable.map(item => item.code))}>全部加入</Button>
          </Space>
          <Space orientation="vertical">{prerequisites.addable.map(item => <Checkbox key={item.code} checked={picked.includes(item.code)} onChange={event => toggle(item.code, event.target.checked)}>{item.name}</Checkbox>)}</Space>
          {skipped.length > 0 && <Alert type="warning" showIcon style={{ marginTop: 8 }} title="未加入的前置权限需已通过其他角色或例外获得，否则该权限可能无法实际使用。" />}
        </section>}
        {prerequisites.readOnly.length > 0 && <Alert type="info" showIcon title={`以下前置权限为历史或待接入项，不能新增授权：${prerequisites.readOnly.map(item => item.name).join("、")}`} />}
        <Alert type={syncable ? "info" : "warning"} showIcon title={syncable
          ? `该角色已有 ${syncable} 条有效授权。下一步将默认勾选同步并按「全部」预填数据范围（仅支持本人的项默认「本人」），可按需调整后预览保存。`
          : "该角色暂无有效授权。保存后还需在「授权管理」把角色分配给人员、部门或职位。"} />
      </Space>}
    </Form>
  </Modal>;
}
