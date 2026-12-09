import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Collapse, Select, Space, Table, Tag, Typography } from "antd";
import { useStickyStack } from "@mmos/ui";
import { spaLinkProps } from "../../shared/navigation/spaLink";
import { usePersistedState } from "../../shared/navigation/usePersistedState";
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

export type DiagnosisLocate = { codes: ReadonlySet<string>; open: (code: string) => void };

function DiagnosisResult({ data, locate, navigate }: { data: Diagnosis; locate?: DiagnosisLocate; navigate?: (path: string) => void }) {
  const outcome = { allowed: ["当前条件通过", "success"], blocked: ["当前不可执行", "error"], conditional: ["有条件通过", "warning"] } as const;
  const operation = Object.values(operations).flat().find(item => item.value === data.operation)?.label;
  const blockers = data.checks.filter(check => check.state === "fail" && check.blocking);
  const pending = data.checks.filter(check => check.state === "pending");
  const messages = (checks: Diagnosis["checks"]) => [...new Set(checks.map(check => {
    if (check.state !== "fail") return check.label;
    const failures: Record<string, string> = {
      "business.application_state": "申请未处于可审核状态",
      "approval.task_state_and_round": "审批待办、单据或轮次不匹配",
      "permission.application_operation_not_allowed": "该申请超出当前人员的审核权限或范围",
      "identity.user_inactive": "账号已停用", "identity.access_ended": "账号访问期限已结束",
      "identity.integration_subject": "此账号不支持交互登录", "identity.user_missing": "人员尚未关联账号",
    };
    return ownValue(failures, check.reason_code) ?? check.label;
  }))];
  const suggestions = [...new Set(data.suggestions)].flatMap(code => { const link = ownValue(suggestionLinks, code); return link ? [{ code, ...link }] : []; });
  return <section className="operation-diagnosis-result" aria-label="诊断结果">
    <Alert showIcon type={outcome[data.outcome][1]} title={<strong>{outcome[data.outcome][0]}</strong>}
      description={<div className="diagnosis-summary">
        <span>{operation} · {data.object_label}</span>
        {!!blockers.length && <ul aria-label="阻塞原因">{messages(blockers).map(message => <li key={message}>{message}</li>)}</ul>}
        {data.outcome === "conditional" && <section aria-label="待校验事项"><strong>待校验事项</strong>
          <ul>{(pending.length ? messages(pending) : ["执行时需重新校验业务条件"]).map(message => <li key={message}>{message}</li>)}</ul>
        </section>}
        {!!suggestions.length && <Space wrap>{suggestions.map(link => <Typography.Link key={link.code} {...spaLinkProps(link.href, navigate)}>{link.label}</Typography.Link>)}</Space>}
      </div>} />
    {!!data.field_access.length && <section aria-label="字段可见性"><Typography.Title level={4}>字段可见性</Typography.Title><Table<Schema["DiagnosisField"]> size="small" rowKey="key" pagination={false} dataSource={data.field_access} columns={[
      { title: "字段", dataIndex: "label" }, { title: "本次可见性", render: (_, row) => <Tag color={row.allowed ? "success" : "default"}>{row.allowed ? "可见" : "不可见"}</Tag> },

    ]} /></section>}
    <Collapse size="small" items={[{ key: "checks", label: "检查详情", children: <>
    {layers.filter(layer => data.checks.some(check => check.layer === layer.key)).map(layer => <section key={layer.key} aria-label={layer.label} className="operation-diagnosis-layer">
      <Typography.Title level={4}>{layer.label}</Typography.Title>
      <ul className="operation-diagnosis-checks">{data.checks.filter(check => check.layer === layer.key).map(check => <li key={check.key}>
        <Space wrap><Tag color={check.state === "pass" ? "success" : check.state === "fail" ? "error" : "warning"}>{check.state === "pass" ? "通过" : check.state === "fail" ? "未通过" : "待校验"}</Tag><strong>{check.label}</strong>{check.blocking === false && <Typography.Text type="secondary">非阻断项</Typography.Text>}</Space>
        {check.detail && <div>{check.detail}</div>}
      </li>)}</ul>
    </section>)}
    {data.permissions.length > 0 && <section aria-label="授权来源">
      <Typography.Title level={4}>授权来源与明确禁止</Typography.Title>

      <Table<Schema["DiagnosisPermission"]> size="small" rowKey="code" pagination={false} scroll={{ x: 720 }} dataSource={data.permissions} locale={{ emptyText: "本次没有相关授权来源" }} columns={[
        { title: "权限", width: 180, render: (_, row) => <><div>{row.label}</div>{locate?.codes.has(row.code) && <Button type="link" size="small" style={{ paddingInline: 0 }} onClick={() => locate.open(row.code)}>在找权限中查看</Button>}</> },
        { title: "本对象判定", width: 130, render: (_, row) => <><Tag color={row.allowed ? "success" : "error"}>{row.allowed ? "通过" : "未通过"}</Tag><div>{ownValue(scopeLabels, row.effective_scope) ?? ownValue({ none: "无有效范围", restricted: "按组合条件判定", all_except_self: "全部（本人除外）" }, row.effective_scope) ?? "按有效范围判定"}</div></> },
        { title: "来源及有效期", render: (_, row) => row.sources.length ? row.sources.map(source => <SourceDetails key={source.reference} source={source} />) : "无来源" },
      ]} />
    </section>}
    </> }]} />
  </section>;
}

const SEARCH_DEBOUNCE_MS = 250;

function DiagnosisSelection({ personId, operation, objectType, search, offset, onSearchChange, onOffsetChange, onDenied, locate, navigate }: {
  personId?: number; operation: Input["operation"]; objectType: Input["object_type"];
  search: string; offset: number; onSearchChange: (value: string) => void; onOffsetChange: (value: number) => void;
  onDenied: (error: unknown) => void; locate?: DiagnosisLocate; navigate?: (path: string) => void;
}) {
  const [object, setObject] = useState<Schema["PermissionDiagnosisOptions"]["items"][number]>();
  const [result, setResult] = useState<Diagnosis>();
  const [error, setError] = useState<string>();
  const [pending, setPending] = useState(false);
  const [debouncedSearch, setDebouncedSearch] = useState(search);
  const searchTimer = useRef<number | undefined>(undefined);
  const request = useRef<{ generation: number; controller?: AbortController; locked: boolean }>({ generation: 0, locked: false });
  useEffect(() => () => window.clearTimeout(searchTimer.current), []);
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
    try { return await permissionApi.diagnosisOptions(objectType, debouncedSearch, offset, signal); }
    catch (cause) { if (!signal.aborted && cause instanceof ApiError && [401, 403].includes(cause.status)) onDenied(cause); throw cause; }
  }, [personId, objectType, debouncedSearch, offset, onDenied]);
  const options = useResource(loader, { preserveDataOnReload: true });
  const changeSearch = (value: string) => {
    cancel();
    onSearchChange(value);
    window.clearTimeout(searchTimer.current);
    if (value === "") {
      setDebouncedSearch("");
      return;
    }
    searchTimer.current = window.setTimeout(() => setDebouncedSearch(value), SEARCH_DEBOUNCE_MS);
  };
  const changePage = (value: number) => { cancel(); setObject(undefined); onOffsetChange(value); };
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
    <div className="diagnosis-action-row"><div className="operation-diagnosis-object">
      <label htmlFor="diagnosis-object">诊断单据</label>
      <Select popupRender={menu => <>{menu}{(offset > 0 || (options.data?.count ?? 0) > 20) && <div className="permission-option-pages" onMouseDown={e => e.preventDefault()}><Space wrap><Button size="small" disabled={!personId || !offset || options.loading} onClick={() => changePage(Math.max(0, offset - 20))}>上一页单据</Button><Button size="small" disabled={!personId || options.loading || offset + 20 >= (options.data?.count ?? 0)} onClick={() => changePage(offset + 20)}>下一页单据</Button><Typography.Text type="secondary">共 {options.data?.count ?? 0} 条</Typography.Text></Space></div>}</>} id="diagnosis-object" aria-label="诊断单据" allowClear disabled={!personId} placeholder={personId ? "搜索并选择单据" : "请先选择人员"} value={object?.id} loading={options.loading} searchValue={search}
        showSearch={{ filterOption: false, onSearch: changeSearch }} notFoundContent={options.loading ? "正在加载单据" : options.error ? "单据加载失败" : "没有可诊断的单据"}
        options={choices.map(row => ({ value: row.id, label: row.label }))} onChange={(id?: number) => { cancel(); setObject(id == null ? undefined : choices.find(row => row.id === id)); }} />


      {personId && options.data?.count === 0 && !options.loading && !options.error && <span role="status">暂无匹配单据</span>}
      {options.error && <Alert type="error" title={errorMessage(options.error)} action={<Button onClick={options.reload}>重试加载单据</Button>} />}
    </div>
    <Button type="primary" aria-label="开始诊断" disabled={!personId || !object || pending} loading={pending} onClick={() => void diagnose()}>开始诊断</Button></div>
    {error && <Alert type="error" showIcon title={error} />}
    {result && <DiagnosisResult data={result} locate={locate} navigate={navigate} />}
  </>;
}

const diagnosisLayers = [":scope > .operation-diagnosis-filters"];

type DiagnosisViewState = {
  personId?: number;
  direction: Direction;
  operation: Input["operation"];
  search: string;
  offset: number;
};

const VALID_DIRECTIONS: readonly Direction[] = ["application", "quotation", "cost"];
const INITIAL_DIAGNOSIS_STATE: DiagnosisViewState = {
  personId: undefined,
  direction: "application",
  operation: "application.approve",
  search: "",
  offset: 0,
};

function normalizeDiagnosisState(raw: unknown, fallback: DiagnosisViewState): DiagnosisViewState {
  if (!raw || typeof raw !== "object") return fallback;
  const candidate = raw as Record<string, unknown>;
  const direction: Direction = typeof candidate.direction === "string" && (VALID_DIRECTIONS as readonly string[]).includes(candidate.direction)
    ? (candidate.direction as Direction)
    : fallback.direction;
  const allowedOps = operations[direction];
  const operation = typeof candidate.operation === "string" && allowedOps.some(item => item.value === candidate.operation)
    ? (candidate.operation as Input["operation"])
    : allowedOps[0].value;
  return {
    personId: typeof candidate.personId === "number" && Number.isSafeInteger(candidate.personId) && candidate.personId > 0
      ? candidate.personId
      : undefined,
    direction,
    operation,
    search: typeof candidate.search === "string" ? candidate.search : "",
    offset: typeof candidate.offset === "number" && Number.isSafeInteger(candidate.offset) && candidate.offset >= 0
      ? candidate.offset
      : 0,
  };
}

export function OperationDiagnosis({ knownPeople, locate, navigate }: { knownPeople: State["people"]; locate?: DiagnosisLocate; navigate?: (path: string) => void }) {
  const panel = useRef<HTMLDivElement>(null);
  useStickyStack(panel, diagnosisLayers);
  const [diagState, setDiagState] = usePersistedState<DiagnosisViewState>(
    "system.permissions.diagnosis",
    INITIAL_DIAGNOSIS_STATE,
    { normalize: normalizeDiagnosisState },
  );
  const { personId, direction, operation, search, offset } = diagState;
  const [denied, setDenied] = useState<string>();
  const onDenied = useCallback((error: unknown) => setDenied(errorMessage(error)), []);
  const onSearchChange = useCallback((value: string) => {
    setDiagState(prev => ({ ...prev, search: value, offset: 0 }));
  }, [setDiagState]);
  const onOffsetChange = useCallback((value: number) => {
    setDiagState(prev => ({ ...prev, offset: value }));
  }, [setDiagState]);
  if (denied) return <Alert showIcon type="error" title={denied} />;
  return <div className="operation-diagnosis" ref={panel}>
    <div className="operation-diagnosis-filters">
      <div><Typography.Text>诊断人员</Typography.Text><PersonSelect compact label="诊断人员" value={personId} known={knownPeople} onChange={value => setDiagState(prev => ({ ...prev, personId: value as number | undefined, search: "", offset: 0 }))} /></div>
      <div><label htmlFor="diagnosis-direction">业务场景</label><Select id="diagnosis-direction" aria-label="诊断方向" value={direction} options={[{ value: "application", label: "立项审核" }, { value: "quotation", label: "报价提交" }, { value: "cost", label: "项目成本查看" }]} onChange={(value: Direction) => setDiagState(prev => ({ ...prev, direction: value, operation: operations[value][0].value, search: "", offset: 0 }))} /></div>
      <div><label htmlFor="diagnosis-operation">诊断操作</label><Select id="diagnosis-operation" aria-label="诊断操作" value={operation} options={operations[direction]} onChange={value => setDiagState(prev => ({ ...prev, operation: value, search: "", offset: 0 }))} /></div>
    </div>
    <DiagnosisSelection key={`${personId ?? "none"}:${direction}:${operation}`} personId={personId} operation={operation} objectType={direction === "application" ? "application" : "project"} search={search} offset={offset} onSearchChange={onSearchChange} onOffsetChange={onOffsetChange} onDenied={onDenied} locate={locate} navigate={navigate} />
  </div>;
}
