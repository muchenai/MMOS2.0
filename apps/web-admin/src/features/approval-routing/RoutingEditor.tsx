import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Checkbox, Form, Input, Pagination, Radio, Select, Space, Switch } from "antd";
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
  const [page, setPage] = useState(1);
  const state = useResource(
    useCallback(
      (signal: AbortSignal) => routingApi.options(kind, search, (page - 1) * 50, signal),
      [kind, search, page],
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
    setPage(1);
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
      {(state.data?.count ?? 0) > 50 && (
        <Pagination
          size="small"
          current={page}
          total={state.data?.count}
          pageSize={50}
          showSizeChanger={false}
          onChange={setPage}
        />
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
  const save = () => {
    if (!preview || !active.current) return;
    const token = preview.preview_token;
    const version = generation.current;
    setPreview(undefined);
    void mutation.run(
      () => saveRequest({ ...draft, reason: draft.reason.trim() }, token),
      () => {
        if (active.current && version === generation.current) onSaved();
      },
    );
  };

  const settingsLayout = layout === "settings";
  const modeSetting = !reassignment && "mode" in draft && (
        <Form.Item label="审批模式">
          <Radio.Group aria-label="审批模式" value={draft.mode} onChange={event => update({ mode: event.target.value } as Partial<Draft>)} options={[{ value: "REQUIRED", label: "必须审批" }, { value: "AUTHORIZED_BYPASS", label: "按免审权限处理" }]} />
          <p className="group-note">必须审批：已有免审权限也需他人审核。按免审权限处理：具备独立写入及免审权限才可直接生效，否则进入审核。</p>
        </Form.Item>
      );
  const enabledControl = !reassignment && "enabled" in draft && <Switch
    aria-label="启用审批配置"
    checked={draft.enabled}
    onChange={enabled => update({ enabled })}
  />;
  const enabledDescription = "停用已发布配置将阻止此类型需要审批的新提交，旧待办继续处理。未配置时沿用旧规则。";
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
  const actionHint = <span className="group-note">先预览候选，再{reassignment ? "确认改派" : "发布配置"} · 版本 {draft.version}</span>;

  return (
    <Form layout="vertical" className={`routing-editor${settingsLayout ? " routing-editor--settings" : ""}`}>
      {settingsLayout ? <div className="routing-settings-body">
        <div className="routing-settings-fields">
          <section className="routing-settings-section routing-settings-toggle" aria-label="审批设置">
            <div className="routing-settings-section-heading">
              <h3>审批设置</h3>
              <Space><span className="routing-toggle-label">启用审批配置</span>{enabledControl}</Space>
            </div>
            {modeSetting}
            <p className="group-note">{enabledDescription}</p>
          </section>
          <section className="routing-settings-section" aria-label="审批人员">
            <div className="routing-settings-section-heading"><h3>审批人员</h3></div>
            <p className="group-note">可指定人员、部门，或同时选择；部门范围可单独设置是否包含子部门。</p>
            {sources}
          </section>
          <section className="routing-settings-section routing-settings-reason" aria-label="变更说明">
            <div className="routing-settings-section-heading"><h3>变更说明</h3></div>
            {reason}
          </section>
        </div>
        <aside className="routing-settings-help" aria-label="生效说明">
          <h3>生效说明</h3>
          <dl>
            <div><dt>发布后生效</dt><dd>仅影响新提交的申请，已生成的待办保持原配置。</dd></div>
            <div><dt>一人处理即可</dt><dd>多人候选中一人通过或退回，即结束本轮审批。</dd></div>
            <div><dt>按实际权限审核</dt><dd>配置不会授予审批权限。提交时固定人员和来源，处理时仍校验当前身份、权限与部门。</dd></div>
          </dl>
        </aside>
      </div> : <>
        <Alert type="info" showIcon title="配置不会授予审批权限；多人候选中一人通过或退回即结束本轮。" description={reassignment ? "改派仅调整当前待审批任务的处理人；已完成任务不受影响，实际处理时仍校验身份和权限。" : "提交时冻结人员和来源。候选资格以预览时为准，处理时仍校验当前身份、权限与部门；变更仅影响新提交。"} />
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
        <section className="routing-preview" aria-label="候选预览">
          <h3>候选预览</h3>
          <CandidateTable candidates={preview.candidates} />
          {!hasApprover && (
            <Alert type="warning" title="没有可通过审批的有效候选，请调整来源或联系权限管理员。" />
          )}
        </section>
      )}
      <footer className={`routing-actions${settingsLayout ? " routing-settings-actions" : ""}`}>
        {settingsLayout && actionHint}
        <Space wrap>
        <Button aria-label="预览候选" loading={mutation.pending} onClick={doPreview}>预览候选</Button>
        <Button
          aria-label={reassignment ? "确认改派" : "发布配置"}
          type="primary"
          loading={mutation.pending}
          disabled={!preview || mutation.pending || ((reassignment || ("mode" in draft ? draft.mode === "REQUIRED" : draft.enabled)) && !hasApprover)}
          onClick={save}
        >
          {reassignment ? "确认改派" : "发布配置"}
        </Button>
        {!settingsLayout && actionHint}
      </Space></footer>
    </Form>
  );
}
