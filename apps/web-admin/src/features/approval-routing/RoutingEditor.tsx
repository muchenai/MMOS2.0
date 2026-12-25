import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Checkbox, Form, Input, Modal, Radio, Select, Space, Switch } from "antd";
import { ApiError, type Schema } from "../projects/api";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { useMutation, useResource } from "../projects/useResource";
import { routingApi } from "./api";
import { CandidateTable } from "./CandidateTable";

type Draft = Schema["RoutingPolicyInput"] | Schema["QuotationPolicyInput"];
type SourceKind = "person" | "department";

function SourceSelect({ kind, value, labels, onKnown, onChange, onDenied }: {
  kind: SourceKind;
  value: number[];
  labels: Map<number, string>;
  onKnown: (rows: Map<number, string>) => void;
  onChange: (ids: number[]) => void;
  onDenied: (error: Error) => void;
}) {
  const [search, setSearch] = useState("");
  const state = useResource(
    useCallback(
      (signal: AbortSignal) => routingApi.options(kind, search, 0, signal),
      [kind, search],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const rows = new Map(labels);
  for (const row of state.data?.items ?? []) rows.set(row.id, row.name);

  useEffect(() => {
    if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) {
      onDenied(state.error);
    }
  }, [state.error, onDenied]);

  const label = kind === "person" ? "指定人员" : "指定部门";
  const options = [...new Set([...value, ...(state.data?.items.map(row => row.id) ?? [])])]
    .map(id => ({ value: id, label: rows.get(id) ?? `#${id}` }));
  const changeSelection = (ids: number[]) => {
    onKnown(rows);
    onChange(ids);
  };
  const searchOptions = (text: string) => {
    onKnown(rows);
    setSearch(text);
  };

  return (
    <Form.Item label={label}>
      <Select
        aria-label={label}
        mode="multiple"
        placeholder={kind === "person" ? "搜索并选择审批人员" : "搜索并选择审批部门"}
        value={value}
        onChange={changeSelection}
        showSearch
        filterOption={false}
        onSearch={searchOptions}
        options={options}
        loading={state.loading}
      />
      {state.error && (
        <Alert type="error" title="选项加载失败" action={<Button onClick={state.reload}>重试选项</Button>} />
      )}
    </Form.Item>
  );
}

export function RoutingEditor<T extends Draft>({
  initial, candidates = [], selectedDepartmentLabels = [], reassignment = false, layout = "default",
  previewRequest, saveRequest, onSaved, onDenied, onReload = onSaved, onDraftChange,
}: {
  initial: T;
  candidates?: Schema["RoutingCandidate"][];
  selectedDepartmentLabels?: Schema["RoutingOption"][];
  reassignment?: boolean;
  layout?: "default" | "settings";
  previewRequest: (body: T) => Promise<Schema["RoutingPreview"]>;
  saveRequest: (body: T, token: string) => Promise<unknown>;
  onSaved: () => void;
  onReload?: () => void;
  onDraftChange?: () => void;
  onDenied: (error: Error) => void;
}) {
  const [draft, setDraft] = useState(initial);
  const [preview, setPreview] = useState<Schema["RoutingPreview"]>();
  const [validation, setValidation] = useState("");
  const [confirmDisableOpen, setConfirmDisableOpen] = useState(false);
  const generation = useRef(0);
  const active = useRef(true);
  const mutation = useMutation(onDenied);
  const [peopleLabels, setPeopleLabels] = useState(new Map(
    candidates.flatMap(row => row.sources
      .filter(source => source.kind === "person")
      .map(source => [source.id, source.name] as const)),
  ));
  const [departmentLabels, setDepartmentLabels] = useState(new Map([
    ...candidates.flatMap(row => row.sources
      .filter(source => source.kind === "department")
      .map(source => [source.id, source.name] as const)),
    ...selectedDepartmentLabels.map(row => [row.id, row.name] as const),
  ]));

  useEffect(() => {
    active.current = true;
    const invalidate = () => {
      active.current = false;
      generation.current++;
      setPreview(undefined);
      setConfirmDisableOpen(false);
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, invalidate);
    return () => {
      invalidate();
      window.removeEventListener(PERMISSIONS_CHANGED_EVENT, invalidate);
    };
  }, []);

  const update = (patch: Partial<Draft>) => {
    onDraftChange?.();
    generation.current++;
    setDraft(current => ({ ...current, ...patch }));
    setPreview(undefined);
    setValidation("");
    setConfirmDisableOpen(false);
  };
  const changeDepartments = (ids: number[]) => {
    update({
      departments: ids.map(id => draft.departments?.find(row => row.id === id)
        ?? { id, include_descendants: false }),
    });
  };
  const changeDescendants = (id: number, checked: boolean) => {
    update({
      departments: draft.departments?.map(row => row.id === id
        ? { ...row, include_descendants: checked }
        : row),
    });
  };
  const hasApprover = preview?.candidates.some(row => row.eligible && row.can_approve) === true;
  const doPreview = () => {
    if (!draft.reason.trim()) {
      setValidation("请填写变更原因");
      return;
    }
    const version = generation.current;
    setPreview(undefined);
    void mutation.run(
      () => previewRequest({ ...draft, reason: draft.reason.trim() }),
      value => {
        if (active.current && version === generation.current) setPreview(value);
      },
    );
  };
  const isDisableSave = !reassignment && "enabled" in draft && !draft.enabled;
  const saveLabel = reassignment ? "确认改派" : isDisableSave ? "保存并停用" : "保存并生效";
  const executeSave = () => {
    if (!preview || !active.current) return;
    const token = preview.preview_token;
    const version = generation.current;
    setConfirmDisableOpen(false);
    setPreview(undefined);
    void mutation.run(
      () => saveRequest({ ...draft, reason: draft.reason.trim() }, token),
      () => {
        if (active.current && version === generation.current) onSaved();
      },
    );
  };
  const save = () => {
    if (!preview || !active.current) return;
    if (isDisableSave) {
      setConfirmDisableOpen(true);
      return;
    }
    executeSave();
  };

  const settingsLayout = layout === "settings";
  const modeSetting = !reassignment && "mode" in draft && (
        <Form.Item label="审批模式">
          <Radio.Group aria-label="审批模式" value={draft.mode} onChange={event => update({ mode: event.target.value } as Partial<Draft>)} options={[{ value: "REQUIRED", label: "必须审批" }, { value: "AUTHORIZED_BYPASS", label: "有免审权限可直通" }]} />
          <p className="group-note">必须审批：提交后需由下方审批人审核。有免审权限可直通：具备免审权限的人员提交后直接生效。</p>
        </Form.Item>
      );
  const enabledControl = !reassignment && "enabled" in draft && <Switch
    aria-label="启用审批配置"
    checked={draft.enabled}
    onChange={enabled => update({ enabled })}
  />;
  const enabledDescription = "停用将阻止需要审批的新提交，旧待办继续处理；未配置时沿用旧规则。";
  const departments = <div className="routing-departments">
    {(draft.departments ?? []).map(department => (
      <div key={department.id}>
        <Checkbox checked={department.include_descendants} onChange={event => changeDescendants(department.id, event.target.checked)}>
          {departmentLabels.get(department.id) ?? `部门 #${department.id}`} 包含子部门
        </Checkbox>
      </div>
    ))}
  </div>;
  const sources = <div className="routing-source-grid">
      <SourceSelect
        kind="person"
        value={draft.person_ids ?? []}
        labels={peopleLabels}
        onKnown={setPeopleLabels}
        onChange={person_ids => update({ person_ids })}
        onDenied={onDenied}
      />
      <div className="routing-department-source">
        <SourceSelect
        kind="department"
        value={(draft.departments ?? []).map(row => row.id)}
        labels={departmentLabels}
        onKnown={setDepartmentLabels}
        onChange={changeDepartments}
        onDenied={onDenied}
        />
        {settingsLayout && departments}
      </div>
    </div>;
  const reason = <Form.Item label="变更原因" required>
        <Input.TextArea
          aria-label="变更原因"
          showCount
          autoSize={{ minRows: 3, maxRows: 6 }}
          placeholder="请说明本次调整的原因，最多 1000 字"
          maxLength={1000}
          value={draft.reason}
          onChange={event => update({ reason: event.target.value })}
        />
      </Form.Item>;

  return (
    <Form layout="vertical" className={`routing-editor${settingsLayout ? " routing-editor--settings" : ""}`}>
      {settingsLayout ? <div className="routing-settings-body">
        <div className="routing-settings-fields">
          <section className="routing-settings-section routing-settings-toggle" aria-label="审批设置">
            <div className="routing-settings-section-heading">
              <h3>审批设置</h3>
              {enabledControl && <Space><span className="routing-toggle-label">启用审批配置</span>{enabledControl}</Space>}
            </div>
            {modeSetting}
            {enabledControl && <p className="group-note">{enabledDescription}</p>}
          </section>
          <section className="routing-settings-section" aria-label="审批人员">
            <div className="routing-settings-section-heading"><h3>审批人员</h3></div>

            {sources}
          </section>
          <section className="routing-settings-section routing-settings-reason" aria-label="变更说明">
            <div className="routing-settings-section-heading"><h3>变更说明</h3></div>
            {reason}
          </section>
        </div>
      </div> : <>
        {modeSetting}
        {enabledControl && <Form.Item label="启用审批配置">{enabledControl}<p className="group-note">{enabledDescription}</p></Form.Item>}
        {sources}
        {departments}
        {reason}
      </>}
      {(validation || mutation.error) && (
        <Alert
          type="error"
          title={validation || mutation.error?.message}
          action={mutation.error instanceof ApiError && mutation.error.status === 409
            ? <Button onClick={onReload}>重新加载最新版本</Button>
            : undefined}
        />
      )}
      {preview && (
        <section className="routing-preview" aria-label="审批人核对">
          <h3>审批人核对</h3>
          <CandidateTable candidates={preview.candidates} />
          {!hasApprover && (
            <Alert type="warning" title="没有可通过审批的有效人员，请调整所选人员/部门或联系权限管理员。" />
          )}
        </section>
      )}
      <footer className={`routing-actions${settingsLayout ? " routing-settings-actions" : ""}`}>
        <Space wrap>
        <Button aria-label="核对审批人" loading={mutation.pending} onClick={doPreview}>核对审批人</Button>
        <Button
          aria-label={saveLabel}
          type="primary"
          danger={isDisableSave}
          loading={mutation.pending}
          disabled={!preview || mutation.pending || ((reassignment || ("mode" in draft ? draft.mode === "REQUIRED" : draft.enabled)) && !hasApprover)}
          onClick={save}
        >
          {saveLabel}
        </Button>
      </Space></footer>
      <Modal
        open={confirmDisableOpen}
        title="确认保存并停用审批配置"
        okText="确认停用"
        cancelText="取消"
        okButtonProps={{ danger: true, loading: mutation.pending }}
        cancelButtonProps={{ disabled: mutation.pending }}
        closable={!mutation.pending}
        keyboard={!mutation.pending}
        mask={{ closable: !mutation.pending }}
        onCancel={() => setConfirmDisableOpen(false)}
        onOk={executeSave}
      >
        <Alert
          type="warning"
          showIcon
          title="停用将阻止需要该审批配置的新立项提交"
          description="保存后审批配置将切换为「已发布 · 已停用」状态，所有依赖此配置的新立项提交均会被拦截（已发起的旧待办不受影响）。如希望立项审批正常生效，请取消并开启「启用审批配置」开关后再保存。"
        />
      </Modal>
    </Form>
  );
}
