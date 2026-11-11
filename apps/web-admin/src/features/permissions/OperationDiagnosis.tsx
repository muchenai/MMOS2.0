import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Descriptions, Empty, Select, Space, Table, Tag, Typography } from "antd";
import { ApiError, type Schema } from "../projects/api";
import { useResource } from "../projects/useResource";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { permissionApi, scopeLabels, type State } from "./api";
import { PersonSelect } from "./PersonSelect";
import "./operationDiagnosis.css";

type Diagnosis = Schema["PermissionDiagnosisOut"];
type Input = Schema["PermissionDiagnosisInput"];
type Direction = "application" | "quotation" | "cost";
const operations: Record<Direction, { value: Input["operation"]; label: string }[]> = {
  application: [{ value: "application.approve", label: "立项通过" }, { value: "application.return", label: "立项退回" }],
  quotation: [{ value: "quotation.submit", label: "报价提交" }],
  cost: [{ value: "project_cost.view", label: "项目成本查看" }],
};
const layers: { key: Schema["DiagnosisCheck"]["layer"]; label: string }[] = [
  { key: "identity", label: "身份与登录" }, { key: "permission", label: "操作权限" },
  { key: "scope", label: "对象范围" }, { key: "business", label: "业务条件" }, { key: "input", label: "输入与并发校验" },
];
const sourceStates: Record<Schema["DiagnosisSource"]["state"], string> = {
  effective: "当前有效", expired: "已过期", not_started: "尚未生效", inactive: "已停用",
  not_applicable: "不适用", legacy_ignored: "旧兼容来源已忽略", unavailable: "来源不可用",
};
const versionKinds: Record<string, string> = {
  application: "立项申请", project: "项目", quotation: "报价", approval_task: "审批任务", approval_instance: "审批实例",
  assignment: "审批分配", approval_assignment: "审批分配", policy: "审批策略", approval_policy: "审批策略", trial_result_revision: "试标结果修订",
};
const suggestionLinks: Record<string, { label: string; href: string }> = {
  review_authorization: { label: "查看授权配置", href: "/permissions" },
  review_person: { label: "查看人员资料", href: "/people" },
  review_approval: { label: "查看立项申请", href: "/applications" },
  review_quotation: { label: "查看报价管理", href: "/quotations" },
};

function ownValue<T>(values: Record<string, T>, key: string): T | undefined {
  return Object.hasOwn(values, key) ? values[key] : undefined;
}

function errorMessage(error: unknown) {
  if (error instanceof ApiError) {
    if (error.status === 401) return "登录已失效，请重新登录";
    if (error.status === 403) return "诊断权限已失效，请刷新页面确认当前权限";
    if (error.status === 404) return "单据不存在或不可诊断，请重新选择";
    if (error.status === 422) return "诊断参数不符合要求，请重新选择人员、操作和单据";
  }
  return "诊断失败，请检查网络后重试";
}

function SourceDetails({ source }: { source: Schema["DiagnosisSource"] }) {
  return <div className="operation-diagnosis-source">
    <Space wrap><strong>{source.label}</strong><Tag color={source.effect === "deny" ? "error" : "default"}>{source.effect === "deny" ? "明确禁止" : "授予"}</Tag><Tag>{sourceStates[source.state]}</Tag></Space>
    <div>{ownValue(scopeLabels, source.scope) ?? "按配置范围"} · {source.matches_object === true ? "匹配本对象" : source.matches_object === false ? "不匹配本对象" : "对象匹配未确定"}</div>
    <Typography.Text type="secondary">{source.valid_from ? `起始 ${formatDateTime(source.valid_from)}` : "未设置起始时间"}；{source.valid_until ? `截止 ${formatDateTime(source.valid_until)}` : "未设置截止时间"}</Typography.Text>
  </div>;
}

function DiagnosisResult({ data }: { data: Diagnosis }) {
  const outcome = { allowed: ["当前条件通过", "success"], blocked: ["当前不可执行", "error"], conditional: ["有条件通过", "warning"] } as const;
  const entryLabels: Record<string, string> = { approve: "立项通过", return: "立项退回", create: "新建报价并提交", submit: "已有草稿提交", requote: "退回后重新报价", view: "查看字段" };
  const suggestions = [...new Set(data.suggestions)].flatMap(code => { const link = ownValue(suggestionLinks, code); return link ? [{ code, ...link }] : []; });
  return <section className="operation-diagnosis-result" aria-label="诊断结果">
    <Typography.Title level={3}>诊断结果</Typography.Title>
    <Alert showIcon type={outcome[data.outcome][1]} title={outcome[data.outcome][0]} description="结果仅反映本次评估时点，不保证实际操作成功。未校验条件需在真实操作时确认；诊断不授予权限。" />
    <Descriptions size="small" column={{ xs: 1, sm: 2, lg: 3 }} items={[
      { key: "person", label: "被诊断人员", children: data.person_name },
      { key: "object", label: "诊断单据", children: data.object_label },
      { key: "operation", label: "诊断操作", children: Object.values(operations).flat().find(item => item.value === data.operation)?.label ?? "已支持操作" },
      { key: "time", label: "评估时间", children: formatDateTime(data.evaluated_at) },
      { key: "mode", label: "权限模式", children: data.permissions_mode === "GRANULAR" ? "精细授权" : "兼容授权" },
      { key: "revision", label: "授权版本", children: data.authorization_revision ?? "未提供" },
      { key: "object-version", label: "对象版本", children: data.object_version ?? "未提供" },
      { key: "entry", label: "操作入口", children: data.entry ? ownValue(entryLabels, data.entry) ?? "当前业务入口" : "不适用" },
      { key: "submission", label: "提交方式", children: data.submission_mode === "direct" ? "直接提交" : data.submission_mode === "review" ? "提交后审核" : "不适用" },
    ]} />
    {layers.map(layer => <section key={layer.key} aria-label={layer.label} className="operation-diagnosis-layer">
      <Typography.Title level={4}>{layer.label}</Typography.Title>
      {data.checks.filter(check => check.layer === layer.key).length ? <ul className="operation-diagnosis-checks">{data.checks.filter(check => check.layer === layer.key).map(check => <li key={check.key}>
        <Space wrap><Tag color={check.state === "pass" ? "success" : check.state === "fail" ? "error" : "warning"}>{check.state === "pass" ? "通过" : check.state === "fail" ? "未通过" : "待校验"}</Tag><strong>{check.label}</strong>{check.blocking === false && <Typography.Text type="secondary">非阻断项</Typography.Text>}</Space>
        {check.detail && <div>{check.detail}</div>}<Typography.Text type="secondary">原因码：{check.reason_code}</Typography.Text>
      </li>)}</ul> : <Typography.Text type="secondary">本次未提供此层检查</Typography.Text>}
    </section>)}
    <section aria-label="授权来源">
      <Typography.Title level={4}>授权来源与明确禁止</Typography.Title>
      <Typography.Paragraph type="secondary">失效或不适用的来源仅供解释，不参与本次有效权限判断。禁止是否命中需结合对象匹配与来源状态。</Typography.Paragraph>
      <Table<Schema["DiagnosisPermission"]> size="small" rowKey="code" pagination={false} scroll={{ x: 720 }} dataSource={data.permissions} locale={{ emptyText: "本次没有相关授权来源" }} columns={[
        { title: "权限", width: 180, render: (_, row) => <><div>{row.label}</div><Typography.Text type="secondary">{row.code}</Typography.Text></> },
        { title: "本对象判定", width: 130, render: (_, row) => <><Tag color={row.allowed ? "success" : "error"}>{row.allowed ? "通过" : "未通过"}</Tag><div>{ownValue(scopeLabels, row.effective_scope) ?? ownValue({ none: "无有效范围", restricted: "按组合条件判定", all_except_self: "全部（本人除外）" }, row.effective_scope) ?? "按有效范围判定"}</div></> },
        { title: "来源及有效期", render: (_, row) => row.sources.length ? row.sources.map(source => <SourceDetails key={source.reference} source={source} />) : "无来源" },
      ]} />
    </section>
    {!!data.field_access.length && <section aria-label="字段可见性"><Typography.Title level={4}>字段可见性</Typography.Title><Table<Schema["DiagnosisField"]> size="small" rowKey="key" pagination={false} scroll={{ x: 520 }} dataSource={data.field_access} columns={[
      { title: "字段", dataIndex: "label" }, { title: "本次可见性", render: (_, row) => <Tag color={row.allowed ? "success" : "default"}>{row.allowed ? "可见" : "不可见"}</Tag> },
      { title: "原因码", render: (_, row) => row.reason_codes.join("、") || "—" },
    ]} /></section>}
    {!!data.pending_checks.length && <section aria-label="待校验事项"><Typography.Title level={4}>待校验事项</Typography.Title><ul>{data.pending_checks.map((item, index) => <li key={index}>{data.checks.find(check => check.reason_code === item)?.label ?? item}</li>)}</ul></section>}
    {!!data.versions.length && <section aria-label="关联记录版本"><Typography.Title level={4}>关联记录版本</Typography.Title><ul>{data.versions.map((version, index) => <li key={index}><span>{ownValue(versionKinds, version.kind) ?? "其他关联记录"} #{version.id}</span>：{version.version == null ? "未提供版本" : `版本 ${version.version}`}</li>)}</ul></section>}
    {!!suggestions.length && <section aria-label="配置建议"><Typography.Title level={4}>配置建议</Typography.Title><Space wrap>{suggestions.map(link => <Typography.Link key={link.code} href={link.href}>{link.label}</Typography.Link>)}</Space></section>}
  </section>;
}

function DiagnosisSelection({ personId, operation, objectType, onDenied }: { personId?: number; operation: Input["operation"]; objectType: Input["object_type"]; onDenied: (error: unknown) => void }) {
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [object, setObject] = useState<Schema["PermissionDiagnosisOptions"]["items"][number]>();
  const [result, setResult] = useState<Diagnosis>();
  const [error, setError] = useState<string>();
  const [pending, setPending] = useState(false);
  const request = useRef<{ generation: number; controller?: AbortController; locked: boolean }>({ generation: 0, locked: false });
  const cancel = useCallback(() => {
    request.current.controller?.abort(); request.current.generation++; request.current.locked = false;
    setResult(undefined); setError(undefined); setPending(false);
  }, []);
  useEffect(() => {
    const current = request.current;
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, cancel);
    return () => { current.controller?.abort(); current.generation++; window.removeEventListener(PERMISSIONS_CHANGED_EVENT, cancel); };
  }, [cancel]);
  const loader = useCallback(async (signal: AbortSignal) => {
    if (!personId) return { count: 0, items: [] };
    try { return await permissionApi.diagnosisOptions(objectType, search, offset, signal); }
    catch (cause) { if (!signal.aborted && cause instanceof ApiError && [401, 403].includes(cause.status)) onDenied(cause); throw cause; }
  }, [personId, objectType, search, offset, onDenied]);
  const options = useResource(loader);
  const changeSearch = (value: string) => { cancel(); setObject(undefined); setSearch(value); setOffset(0); options.reload(); };
  const changePage = (value: number) => { cancel(); setObject(undefined); setOffset(value); options.reload(); };
  async function diagnose() {
    if (!personId || !object || request.current.locked) return;
    const body: Input = { person_id: personId, object_type: objectType, object_id: object.id, operation };
    const controller = new AbortController(); const generation = ++request.current.generation;
    request.current.controller = controller; request.current.locked = true;
    setPending(true); setResult(undefined); setError(undefined);
    try {
      const data = await permissionApi.diagnose(body, controller.signal);
      if (controller.signal.aborted || generation !== request.current.generation) return;
      if (data.person_id !== body.person_id || data.object_type !== body.object_type || data.object_id !== body.object_id || data.operation !== body.operation) { setError("诊断结果与当前选择不一致，请重新诊断"); return; }
      setResult(data);
    } catch (cause) {
      if (controller.signal.aborted || generation !== request.current.generation) return;
      if (cause instanceof ApiError && [401, 403].includes(cause.status)) onDenied(cause);
      else { setError(errorMessage(cause)); if (cause instanceof ApiError && cause.status === 404) setObject(undefined); }
    } finally {
      if (!controller.signal.aborted && generation === request.current.generation) { request.current.locked = false; setPending(false); }
    }
  }
  const rows = options.data?.items ?? [];
  const choices = object && !rows.some(row => row.id === object.id) ? [object, ...rows] : rows;
  return <>
    <div className="operation-diagnosis-object">
      <label htmlFor="diagnosis-object">诊断单据</label>
      <Select id="diagnosis-object" aria-label="诊断单据" disabled={!personId} placeholder={personId ? "搜索并选择单据" : "请先选择人员"} value={object?.id} loading={options.loading} searchValue={search}
        showSearch={{ filterOption: false, onSearch: changeSearch }} notFoundContent={options.loading ? "正在加载单据" : options.error ? "单据加载失败" : "没有可诊断的单据"}
        options={choices.map(row => ({ value: row.id, label: row.label }))} onChange={(id: number) => { cancel(); setObject(rows.find(row => row.id === id)); }} />
      <Space wrap><Button size="small" disabled={!personId || !offset || options.loading} onClick={() => changePage(Math.max(0, offset - 20))}>上一页单据</Button><Button size="small" disabled={!personId || options.loading || offset + 20 >= (options.data?.count ?? 0)} onClick={() => changePage(offset + 20)}>下一页单据</Button><Typography.Text type="secondary">共 {options.data?.count ?? 0} 条</Typography.Text></Space>
      {personId && !options.loading && !options.error && options.data?.count === 0 ? <Typography.Text type="secondary" role="status">没有可诊断的单据，请调整搜索条件</Typography.Text> : null}
      {options.error && <Alert type="error" title={errorMessage(options.error)} action={<Button onClick={options.reload}>重试加载单据</Button>} />}
    </div>
    <Button type="primary" aria-label="开始诊断" disabled={!personId || !object || pending} loading={pending} onClick={() => void diagnose()}>开始诊断</Button>
    {error && <Alert type="error" showIcon title={error} />}
    {result ? <DiagnosisResult data={result} /> : !pending && !error && <Empty description="选择人员、操作和单据后，点击开始诊断" />}
  </>;
}

export function OperationDiagnosis({ knownPeople }: { knownPeople: State["people"] }) {
  const [personId, setPersonId] = useState<number>();
  const [direction, setDirection] = useState<Direction>("application");
  const [operation, setOperation] = useState<Input["operation"]>("application.approve");
  const [denied, setDenied] = useState<string>();
  const onDenied = useCallback((error: unknown) => setDenied(errorMessage(error)), []);
  if (denied) return <Alert showIcon type="error" title={denied} />;
  return <div className="operation-diagnosis">
    <Alert type="info" showIcon title="只读解释，不改变授权或业务状态" description="仅支持立项通过与退回、报价提交、项目成本查看。每次诊断需要手动点击，真实操作仍会重新校验。" />
    <div className="operation-diagnosis-filters">
      <div><Typography.Text>诊断人员</Typography.Text><PersonSelect label="诊断人员" value={personId} known={knownPeople} onChange={value => setPersonId(value as number)} /></div>
      <div><label htmlFor="diagnosis-direction">诊断方向</label><Select id="diagnosis-direction" aria-label="诊断方向" value={direction} options={[{ value: "application", label: "立项审核" }, { value: "quotation", label: "报价提交" }, { value: "cost", label: "项目成本查看" }]} onChange={(value: Direction) => { setDirection(value); setOperation(operations[value][0].value); }} /></div>
      <div><label htmlFor="diagnosis-operation">诊断操作</label><Select id="diagnosis-operation" aria-label="诊断操作" value={operation} options={operations[direction]} onChange={setOperation} /></div>
    </div>
    <DiagnosisSelection key={`${personId ?? "none"}:${direction}:${operation}`} personId={personId} operation={operation} objectType={direction === "application" ? "application" : "project"} onDenied={onDenied} />
  </div>;
}
