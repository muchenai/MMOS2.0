import { FinanceFieldMatrix } from "./FinanceFieldMatrix";
import { permissionIsReadOnly } from "./permissionAvailability";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import dayjs from "dayjs";
import { Alert, Button, Checkbox, Collapse, Form, Input, Modal, Radio, Select, Space, Steps, Switch, Table, Tag, TreeSelect, Typography } from "antd";
import { DatePicker } from "@mmos/ui";
import type { Schema } from "../projects/api";
import { useMutation } from "../projects/useResource";
import { type Change, type Scope, type State, changeInput, permissionApi, scopeLabels } from "./api";
import { defaultPermissionScope, defaultScopeInput, reconcileSyncScopes, type CatalogPermission } from "./permissionCatalog";
import { OperationTable } from "./PermissionManagementPage";
import { PersonSelect } from "./PersonSelect";
import { RolePermissionSync } from "./RolePermissionSync";
import { PermissionDescription, PermissionGroups, PermissionStatus } from "./PermissionGroups";
import { RolePermissionPicker } from "./RolePermissionPicker";
import { BEFORE_NAVIGATE } from "../../shared/navigationGuard";
import { departmentTree } from "./permissionHelpers";

const EMPTY_SCOPES: Scope[] = [];
const EMPTY_CODES: string[] = [];
const SCOPE_ENTRIES = Object.entries(scopeLabels);

function EditorFrame({ role, title, close, footer, children }: { role: boolean; title: string; close: () => void; footer: ReactNode; children: ReactNode }) {
  return role
    ? <section role="dialog" aria-label={title} className="role-editor-workspace"><div className="role-toolbar"><Button onClick={close}>返回角色列表</Button><Typography.Title level={4} style={{ margin: 0 }}>{title}</Typography.Title></div>{children}<div className="role-editor-footer">{footer}</div></section>
    : <Modal open title={title} width={1100} style={{ top: 24, maxWidth: "calc(100vw - 32px)" }} styles={{ body: { maxHeight: "calc(100vh - 210px)", overflowY: "auto", paddingRight: 4 } }} footer={<div className="role-editor-modal-footer">{footer}</div>} onCancel={close} destroyOnHidden>{children}</Modal>;
}

// `preset` pre-fills a draft opened from the permission locator; `initial` stays the saved record so
// newly added permissions (and their sync scopes) are computed against what is actually stored.
export function PermissionEditor({ initial, preset, data, onClose, onSaved, onDenied }: { initial: Change; preset?: Partial<Change>; data: State; onClose: () => void; onSaved: () => void; onDenied: (error: Error) => void }) {
  const [draft, setDraft] = useState<Change>(() => {
    const base: Change = { ...changeInput(initial), sync_existing_bindings: false, sync_scopes: [], sync_binding_ids: [], ...(!initial.id && initial.kind === "binding" && initial.target_type === "person" ? { person_ids: initial.person_ids ?? (initial.person_id ? [initial.person_id] : []), person_id: null } : {}), ...preset };
    return base.kind === "role" ? { ...base, sync_scopes: reconcileSyncScopes(data.catalog, initial.permission_codes, base.permission_codes, base.sync_scopes, base.sync_existing_bindings) } : base;
  });
  const [basic, setBasic] = useState(initial.kind === "role" && !initial.id);
  const [discard, setDiscard] = useState(false);
  const [preview, setPreview] = useState<Schema["AuthorizationPreview"]>();
  const [validation, setValidation] = useState("");
  const generation = useRef(preset ? 1 : 0);
  const mutation = useMutation(onDenied);
  useEffect(() => {
    const beforeUnload = (event: BeforeUnloadEvent) => { if (generation.current || mutation.pending) { event.preventDefault(); event.returnValue = ""; } };
    const beforeNavigate = (event: Event) => {
      if (mutation.pending || (generation.current && !window.confirm("有未保存的权限配置，是否放弃修改并离开？"))) event.preventDefault();
    };
    window.addEventListener("beforeunload", beforeUnload);
    window.addEventListener(BEFORE_NAVIGATE, beforeNavigate);
    return () => { window.removeEventListener("beforeunload", beforeUnload); window.removeEventListener(BEFORE_NAVIGATE, beforeNavigate); };
  }, [mutation.pending]);
  const update = useCallback((patch: Partial<Change>) => {
    generation.current++;
    setDraft((value) => {
      const next = { ...value, ...patch };
      if (next.kind === "role" && (patch.permission_codes !== undefined || patch.sync_existing_bindings !== undefined)) {
        next.sync_scopes = reconcileSyncScopes(data.catalog, initial.permission_codes, next.permission_codes, next.sync_scopes, next.sync_existing_bindings);
        if (!next.sync_existing_bindings) {
          next.sync_binding_ids = [];
        }
      }
      return next;
    });
    setPreview(undefined);
    setValidation("");
  }, [data.catalog, initial.permission_codes]);

  const departmentTreeData = useMemo(() => departmentTree(data.departments), [data.departments]);
  const departmentNameById = useMemo(() => new Map(data.departments.map((item) => [item.id, item.name])), [data.departments]);
  const financeCodeSet = useMemo(() => new Set(data.catalog.filter(p => p.finance_field).map(p => p.code)), [data.catalog]);
  const initialCodeSet = useMemo(() => new Set(initial.permission_codes ?? EMPTY_CODES), [initial.permission_codes]);
  const draftRoleCodes = draft.permission_codes ?? EMPTY_CODES;
  const draftRoleCodeSet = useMemo(() => new Set(draftRoleCodes), [draftRoleCodes]);
  const added = useMemo(
    () => data.catalog.filter(item => draftRoleCodeSet.has(item.code) && !initialCodeSet.has(item.code)),
    [data.catalog, draftRoleCodeSet, initialCodeSet],
  );
  const removedRoleCount = useMemo(
    () => (initial.permission_codes ?? EMPTY_CODES).filter(code => !draftRoleCodeSet.has(code)).length,
    [initial.permission_codes, draftRoleCodeSet],
  );
  const batch = draft.kind === "binding" && !draft.id && draft.target_type === "person";
  const role = useMemo(() => data.roles.find((item) => item.id === draft.role_id), [data.roles, draft.role_id]);
  const permissions = useMemo(() => {
    const roleCodes = role ? new Set(role.permission_codes) : null;
    const base = draft.kind === "binding"
      ? (roleCodes ? data.catalog.filter((item) => roleCodes.has(item.code)) : [])
      : data.catalog;
    return base.toSorted((a, b) => `${a.module}/${a.object}`.localeCompare(`${b.module}/${b.object}`));
  }, [data.catalog, draft.kind, role]);
  const permissionByCode = useMemo(() => new Map(permissions.map(item => [item.code, item])), [permissions]);
  const draftScopes = draft.scopes ?? EMPTY_SCOPES;
  const scopeByCode = useMemo(() => new Map(draftScopes.map(item => [item.permission_code, item])), [draftScopes]);
  const scopeCodes = useMemo(() => draftScopes.map(item => item.permission_code), [draftScopes]);
  const selectedCodes = draft.kind === "role" ? draftRoleCodes : scopeCodes;
  const selectedCodeSet = useMemo(() => new Set(selectedCodes), [selectedCodes]);
  const visiblePermissions = useMemo(
    () => draft.kind === "role" ? permissions : permissions.filter((item) => !item.deprecated || selectedCodeSet.has(item.code)),
    [draft.kind, permissions, selectedCodeSet],
  );
  const nonFinanceVisiblePermissions = useMemo(
    () => visiblePermissions.filter(p => !p.finance_field || (draft.kind === "exception" && Boolean(draft.id))),
    [visiblePermissions, draft.kind, draft.id],
  );
  const selectablePermissions = useMemo(() => visiblePermissions.filter((item) => !permissionIsReadOnly(item)), [visiblePermissions]);
  const selectedSelectableCount = useMemo(
    () => selectablePermissions.filter((item) => selectedCodeSet.has(item.code)).length,
    [selectablePermissions, selectedCodeSet],
  );
  const allSelectableSelected = selectablePermissions.length > 0 && selectedSelectableCount === selectablePermissions.length;
  const someSelectableSelected = selectedSelectableCount > 0 && !allSelectableSelected;
  const readOnlyCount = visiblePermissions.length - selectablePermissions.length;
  const selectedRoleRows = useMemo(
    () => draft.kind === "role" ? permissions.filter((row) => draftRoleCodeSet.has(row.code)) : [],
    [draft.kind, permissions, draftRoleCodeSet],
  );
  const activeRoleRows = useMemo(() => selectedRoleRows.filter((row) => !row.deprecated), [selectedRoleRows]);
  const deprecatedRoleRows = useMemo(() => selectedRoleRows.filter((row) => row.deprecated), [selectedRoleRows]);

  const setScope = useCallback((code: string, patch?: Partial<Scope>) => {
    generation.current++;
    setDraft((value) => {
      const scopes = value.scopes ?? [];
      const rest = value.kind === "exception" ? [] : scopes.filter((item) => item.permission_code !== code);
      const current = scopes.find((item) => item.permission_code === code);
      const permission = permissionByCode.get(code);
      const fallback = permission ? defaultPermissionScope(permission) : "all";
      return {
        ...value,
        scopes: patch ? [...rest, { permission_code: code, scope: fallback, department_ids: [], person_ids: [], ...current, ...patch }] : rest,
      };
    });
    setPreview(undefined);
    setValidation("");
  }, [permissionByCode]);

  const selectGroup = useCallback((codes: string[], checked: boolean) => {
    const validCodes = codes.filter((code) => {
      const item = permissionByCode.get(code);
      return Boolean(item && !permissionIsReadOnly(item));
    });
    const validSet = new Set(validCodes);
    generation.current++;
    setDraft((value) => {
      if (value.kind === "role") {
        const nextCodes = checked
          ? [...new Set([...(value.permission_codes ?? []), ...validCodes])]
          : value.permission_codes?.filter((code) => !validSet.has(code));
        const next = { ...value, permission_codes: nextCodes };
        next.sync_scopes = reconcileSyncScopes(data.catalog, initial.permission_codes, next.permission_codes, next.sync_scopes, next.sync_existing_bindings);
        return next;
      }
      if (value.kind === "binding") {
        const scopes = value.scopes ?? [];
        const existingSet = new Set(scopes.map(scope => scope.permission_code));
        return {
          ...value,
          scopes: checked
            ? [...scopes, ...permissions.filter((item) => validSet.has(item.code) && !existingSet.has(item.code)).map((item): Scope => defaultScopeInput(item))]
            : scopes.filter((item) => !validSet.has(item.permission_code)),
        };
      }
      return value;
    });
    setPreview(undefined);
    setValidation("");
  }, [data.catalog, initial.permission_codes, permissionByCode, permissions]);

  const onRolePickerChange = useCallback((permission_codes: string[]) => update({ permission_codes }), [update]);
  const onFinanceChange = useCallback((_: string[], scopes?: Scope[]) => {
    update({
      scopes: draft.kind === "exception"
        ? scopes?.filter(s => financeCodeSet.has(s.permission_code))
        : scopes,
    });
  }, [draft.kind, financeCodeSet, update]);

  const renderPermissionTable = useCallback((rows: CatalogPermission[]) => (
    <Table rowKey="code" pagination={{ pageSize: 20, hideOnSinglePage: true, showSizeChanger: false }} size="small" scroll={{ x: 850 }} dataSource={rows} columns={[
      { title: "操作", render: (_, row) => <>{draft.kind === "exception" ? <Radio disabled={permissionIsReadOnly(row)} checked={scopeByCode.has(row.code)} onChange={() => setScope(row.code, { scope: defaultPermissionScope(row) })}>{row.name}</Radio> : <Checkbox disabled={permissionIsReadOnly(row)} checked={scopeByCode.has(row.code)} onChange={(e) => setScope(row.code, e.target.checked ? { scope: defaultPermissionScope(row) } : undefined)}>{row.name}</Checkbox>}{row.high_risk && <Tag color="red" style={{ marginInlineStart: 8 }}>高风险</Tag>}<PermissionDescription permission={row} /><PermissionStatus permission={row} /></> },
      { title: "数据范围", render: (_, row) => { const value = scopeByCode.get(row.code); return <Select aria-label={`${row.name}数据范围`} style={{ minWidth: 190 }} disabled={permissionIsReadOnly(row) || !value} value={value?.scope} options={SCOPE_ENTRIES.map(([scope, label]) => ({ value: scope, label: row.supported_scopes.includes(scope) ? label : `${label}（业务不支持）`, disabled: !row.supported_scopes.includes(scope) }))} onChange={(scope: Scope["scope"]) => setScope(row.code, { scope, department_ids: [], person_ids: [] })} />; } },
      { title: "指定目标", render: (_, row) => { const value = scopeByCode.get(row.code); return value?.scope === "departments" ? <TreeSelect aria-label={`${row.name}指定部门`} disabled={permissionIsReadOnly(row)} style={{ minWidth: 200 }} multiple showSearch treeNodeFilterProp="title" treeDefaultExpandAll treeData={departmentTreeData} value={value.department_ids} onChange={(department_ids: number[]) => setScope(row.code, { department_ids })} /> : value?.scope === "people" && !permissionIsReadOnly(row) ? <PersonSelect compact label={`${row.name}指定人员`} multiple known={data.people} value={value.person_ids} onChange={(person_ids) => setScope(row.code, { person_ids: (person_ids as number[] | undefined) ?? [] })} /> : "无需指定"; } },
    ]} />
  ), [draft.kind, scopeByCode, departmentTreeData, data.people, setScope]);

  const positionOptions = useMemo(
    () => data.positions
      .filter((row) => draft.target_type !== "department_position" || (draft.department_id != null && row.department_id === draft.department_id))
      .map((row) => {
        const deptName = row.department_id != null ? departmentNameById.get(row.department_id) : undefined;
        return {
          value: row.id,
          label: deptName ? `${deptName} / ${row.name} (#${row.id})` : `${row.name} (#${row.id})`,
          disabled: row.status !== "ACTIVE",
        };
      }),
    [data.positions, draft.target_type, draft.department_id, departmentNameById],
  );
  const roleOptions = useMemo(
    () => data.roles.map((row) => ({ value: row.id, label: row.name, disabled: !row.is_active })),
    [data.roles],
  );
  const onPersonChange = useCallback(
    (value: number | number[] | undefined) => update(batch ? { person_ids: (value as number[] | undefined) ?? [], person_id: null } : { person_id: (value as number | undefined) ?? null }),
    [batch, update],
  );
  const timeRangeInvalid = Boolean(
    draft.valid_from && draft.valid_until && dayjs(draft.valid_until).valueOf() <= dayjs(draft.valid_from).valueOf(),
  );
  const previewDraft = () => {
    if (draft.kind === "role") {
      if (!draft.name?.trim() && !draft.reason.trim()) { setValidation("请填写角色名称和变更原因。"); return; }
      if (!draft.name?.trim()) { setValidation("请填写角色名称。"); return; }
      if (!draft.reason.trim()) { setValidation("请填写变更原因。"); return; }
    } else if (draft.kind === "binding") {
      if ((draft.target_type === "department" || draft.target_type === "department_position") && !draft.department_id) {
        setValidation("请选择授权部门。");
        return;
      }
      if ((draft.target_type === "position" || draft.target_type === "department_position") && !draft.position_id) {
        setValidation("请选择授权职位。");
        return;
      }
      if (batch && !draft.person_ids?.length) { setValidation("请选择至少一位授权人员。"); return; }
      if (batch && (draft.person_ids?.length ?? 0) > 100) { setValidation("每批最多选择 100 位授权人员。"); return; }
      if (!batch && draft.target_type === "person" && !draft.person_id) { setValidation("请选择授权人员。"); return; }
      if (!draft.role_id) { setValidation("请选择角色。"); return; }
      if (timeRangeInvalid) { setValidation("失效时间必须晚于生效时间。"); return; }
      if (!draft.reason.trim()) { setValidation("请填写变更原因。"); return; }
    } else {
      if (!draft.person_id) { setValidation("请选择授权人员。"); return; }
      if (timeRangeInvalid) { setValidation("失效时间必须晚于生效时间。"); return; }
      if (!draft.reason.trim()) { setValidation("请填写变更原因。"); return; }
    }
    if (draft.sync_existing_bindings) {
      if (added.some(item => !draft.sync_scopes?.some(scope => scope.permission_code === item.code))) { setValidation("请为每项新增权限选择同步数据范围。"); return; }
      if (!draft.sync_scopes?.length) { setValidation("请至少选择一项需要同步数据范围的权限。"); return; }
    }
    const version = generation.current;
    void mutation.run(() => permissionApi.preview(draft), (value) => { if (version === generation.current) setPreview(value); });
  };
  const close = () => { if (generation.current && !mutation.pending) setDiscard(true); else if (!mutation.pending) onClose(); };
  const footerContent = <>
    {draft.kind === "role" && <Typography.Text>已选 {activeRoleRows.length} 项{deprecatedRoleRows.length > 0 ? `（另保留 ${deprecatedRoleRows.length} 项历史权限）` : ""} · 新增 {added.length} · 移除 {removedRoleCount} 项</Typography.Text>}
    <Space>
      {basic ? <Button type="primary" onClick={() => { if (!draft.name?.trim() || !draft.reason.trim()) { setValidation("请填写角色名称和变更原因。"); return; } setValidation(""); setBasic(false); }}>下一步：配置权限</Button> : <><Button aria-label="预览影响" onClick={previewDraft} loading={mutation.pending}>预览影响</Button><Button type="primary" disabled={!preview || mutation.pending} onClick={() => {
        if (!preview) return;
        const token = preview.preview_token;
        setPreview(undefined);
        void mutation.run(() => permissionApi.save({ ...draft, preview_token: token }), onSaved);
      }}>确认保存配置</Button></>}
      <Button disabled={mutation.pending} onClick={close}>取消</Button>
    </Space>
  </>;
  return <><EditorFrame role={draft.kind === "role"} title={draft.kind === "role" ? "角色配置" : draft.kind === "binding" ? "授权配置" : "人员例外配置"} close={close} footer={footerContent}>
    <Form layout="vertical" disabled={mutation.pending}>
      <Space orientation="vertical" style={{ width: "100%" }}>
        {draft.kind === "role" && <Steps size="small" current={preview ? 2 : basic ? 0 : 1} items={[{ title: "基本信息" }, { title: "配置权限" }, { title: "确认影响" }]} />}
        {draft.kind === "role" ? <>
          <Form.Item label="角色名称" required><Input aria-label="角色名称" placeholder="请输入角色名称，如项目经理、质检主管" maxLength={150} value={draft.name ?? ""} onChange={(e) => update({ name: e.target.value })} /></Form.Item>
          <Form.Item label="说明"><Input.TextArea aria-label="说明" placeholder="请输入角色职责、适用岗位与权限范围说明" maxLength={1000} value={draft.description ?? ""} onChange={(e) => update({ description: e.target.value })} /></Form.Item>
          {!basic && <>
          <Space wrap>
            <RolePermissionPicker permissions={permissions} selectedCodes={draftRoleCodes} onChange={onRolePickerChange} />
            <Button disabled={!selectablePermissions.length || allSelectableSelected} onClick={() => selectGroup(selectablePermissions.map((item) => item.code), true)}>一键全选全部权限</Button>
            <Button disabled={!selectedSelectableCount} onClick={() => selectGroup(selectablePermissions.map((item) => item.code), false)}>清空已选权限</Button>
          </Space>
          <Table rowKey="code" size="small" pagination={{ pageSize: 10 }} dataSource={activeRoleRows} scroll={{ x: 600 }} columns={[
            { title: "已选权限", render: (_, row) => <><Typography.Text strong>{row.name}</Typography.Text>{row.high_risk && <Tag color="red" style={{ marginInlineStart: 8 }}>高风险</Tag>}<PermissionDescription permission={row} /></> },
            { title: "可配置数据范围", render: (_, row) => row.supported_scopes.map((scope) => scopeLabels[scope] ?? scope).join("、") },
            { title: "业务接入", render: (_, row) => <PermissionStatus permission={row} /> },
            { title: "操作", render: (_, row) => <Button type="link" disabled={permissionIsReadOnly(row)} onClick={() => update({ permission_codes: draft.permission_codes?.filter(code => code !== row.code) })}>移除</Button> },
          ]} />
          {deprecatedRoleRows.length > 0 && <Collapse size="small" items={[{
            key: "deprecated",
            label: `保留的历史权限 · 只读（${deprecatedRoleRows.length} 项，保存时原样保留）`,
            children: <Table rowKey="code" size="small" pagination={false} dataSource={deprecatedRoleRows} scroll={{ x: 560 }} columns={[
              { title: "历史权限", render: (_, row) => <><Typography.Text strong>{row.name}</Typography.Text><PermissionDescription permission={row} /></> },
              { title: "业务接入", render: (_, row) => <PermissionStatus permission={row} /> },
            ]} />,
          }]} />}
          {!!draft.id && <RolePermissionSync draft={draft} data={data} added={added} rolePermissions={activeRoleRows} update={update} />}</>}
        </> : <>
          {draft.kind === "binding" && <>
            <Form.Item label="授权对象类型" required><Select aria-label="授权对象类型" value={draft.target_type} onChange={(value) => update({ target_type: value, department_id: null, position_id: null, person_id: null, person_ids: [], include_descendants: false })} options={[{ value: "department", label: "部门" }, { value: "position", label: "职位（按 ID）" }, { value: "department_position", label: "部门 + 职位" }, { value: "person", label: "人员" }]} /></Form.Item>
            {(draft.target_type === "department" || draft.target_type === "department_position") && <Form.Item label="授权部门" required><TreeSelect aria-label="授权部门" placeholder="搜索并选择授权部门" allowClear showSearch treeNodeFilterProp="title" value={draft.department_id} treeData={departmentTreeData} onChange={(value) => update({ department_id: value ?? null, position_id: null })} treeDefaultExpandAll /></Form.Item>}
            {(draft.target_type === "position" || draft.target_type === "department_position") && <Form.Item label="授权职位" required><Select aria-label="授权职位" placeholder={draft.target_type === "department_position" && !draft.department_id ? "请先选择授权部门" : "搜索并选择授权职位"} allowClear showSearch={{ optionFilterProp: "label" }} value={draft.position_id} onChange={(value) => update({ position_id: value ?? null })} options={positionOptions} /></Form.Item>}
            {draft.target_type === "department" && <Checkbox checked={draft.include_descendants} onChange={(e) => update({ include_descendants: e.target.checked })}>授权对象包含下级部门成员（独立于数据范围）</Checkbox>}
            <Form.Item label="角色" required><Select aria-label="角色" placeholder="搜索并选择角色" allowClear showSearch={{ optionFilterProp: "label" }} value={draft.role_id} onChange={(value) => update({ role_id: value ?? null, scopes: [] })} options={roleOptions} /></Form.Item>
          </>}
          {(draft.kind === "exception" || draft.target_type === "person") && <Form.Item label="授权人员" required extra={batch ? `已选择 ${draft.person_ids?.length ?? 0} 人，每批最多 100 人；保存后每人生成独立授权记录。` : undefined}><PersonSelect compact label="授权人员" multiple={batch} value={batch ? draft.person_ids ?? [] : draft.person_id} onChange={onPersonChange} known={data.people} /></Form.Item>}
          {draft.kind === "exception" && <Form.Item label="例外类型" required><Select aria-label="例外类型" value={draft.effect} onChange={(value) => update({ effect: value })} options={[{ value: "allow", label: "额外授予" }, { value: "deny", label: "明确禁止（优先扣除）" }]} /></Form.Item>}
          <Alert type="info" title="本部门：授权人员当前有效主任职部门。" />
          {draft.kind === "exception" && <Typography.Paragraph type="secondary">新建客户或财务字段例外支持一次预览保存最多 500 项。其他例外和修改已有例外保持单项。</Typography.Paragraph>}
          {draft.kind === "binding" && role && <div className="role-binding-bulk-bar">
            <Checkbox aria-label="一键全选该角色权限" disabled={!selectablePermissions.length} checked={allSelectableSelected} indeterminate={someSelectableSelected} onChange={(e) => selectGroup(selectablePermissions.map((item) => item.code), e.target.checked)}>一键全选该角色权限</Checkbox>
            <Typography.Text type="secondary">
              当前角色「{role.name}」共 {visiblePermissions.length} 项权限（可授予 {selectablePermissions.length} 项），已选 {selectedSelectableCount} 项
              {readOnlyCount > 0 ? `，另有 ${readOnlyCount} 项只读不可变更` : ""}
            </Typography.Text>
          </div>}
          {(draft.kind === "binding" || !draft.id) && <FinanceFieldMatrix permissions={visiblePermissions} selectedCodes={scopeCodes} scopes={draftScopes} deny={draft.kind === "exception" && draft.effect === "deny"} bulkSelect={draft.kind === "binding"} onChange={onFinanceChange} />}
          <PermissionGroups permissions={nonFinanceVisiblePermissions} selectedCodes={scopeCodes} onSelectGroup={draft.kind === "binding" ? selectGroup : undefined}>{renderPermissionTable}</PermissionGroups>
          <Space wrap align="start">
            <Form.Item label="生效时间"><DatePicker aria-label="生效时间" showTime value={draft.valid_from ? dayjs(draft.valid_from) : null} placeholder="立即" onChange={(value) => update({ valid_from: value?.toISOString() ?? null })} /></Form.Item>
            <Form.Item label="失效时间" validateStatus={timeRangeInvalid ? "error" : undefined} help={timeRangeInvalid ? "失效时间必须晚于生效时间" : undefined}><DatePicker aria-label="失效时间" showTime value={draft.valid_until ? dayjs(draft.valid_until) : null} placeholder="长期" onChange={(value) => update({ valid_until: value?.toISOString() ?? null })} /></Form.Item>
          </Space>
        </>}
        <Form.Item label="启用配置"><Switch aria-label="启用配置" checked={draft.is_active} onChange={(value) => update({ is_active: value })} /></Form.Item>
        <Form.Item label="变更原因" required><Input.TextArea showCount aria-label="变更原因" placeholder="请填写本次权限配置变更原因，如岗位调整、业务范围变更等" value={draft.reason} maxLength={1000} onChange={(e) => update({ reason: e.target.value })} /></Form.Item>
        {(validation || mutation.error) && <Alert type="error" title={validation || mutation.error?.message} />}
        {preview && <><Typography.Title level={5}>影响预览：{preview.affected_count} 人</Typography.Title><Alert type="warning" title={preview.notice} /><Table rowKey="person_id" dataSource={preview.changes} columns={[{ title: "受影响人员", dataIndex: "name" }]} expandable={{ expandedRowRender: (row) => <><Typography.Text strong>变更前</Typography.Text><OperationTable rows={row.before} data={data} /><Typography.Text strong>变更后</Typography.Text><OperationTable rows={row.after} data={data} /></> }} /></>}
      </Space>
    </Form>
  </EditorFrame>{discard && <Modal open title="放弃未保存的修改？" onCancel={() => setDiscard(false)} onOk={onClose} okText="放弃修改" cancelText="继续编辑">关闭后，本次配置不会保存。</Modal>}</>;
}
