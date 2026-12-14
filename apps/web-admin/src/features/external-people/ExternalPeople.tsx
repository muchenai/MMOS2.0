import { useCallback, useEffect, useMemo, useState } from "react";
import { DetailPageHeader, EntityListPage, FilterPanel } from "@mmos/ui";
import { Alert, Button, Descriptions, Flex, Segmented, Select, Space, Table, Typography, Tag } from "antd";
import { api, ApiError } from "../projects/api";
import { ResourceState } from "../projects/ResourceState";
import { useResource } from "../projects/useResource";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { useClampPage, useUrlSyncedPersistedState } from "../../shared/navigation/usePersistedState";
import { externalPeopleApi, type ExternalPerson, type ExternalPersonRow } from "./api";
import { ExternalPersonCommand, type Command } from "./ExternalPersonCommand";

const identityLabel = (value: string) => value === "VERIFIED" ? "已核实" : value === "MERGED" ? "已关联" : value === "UNVERIFIED" ? "未核实" : "—";
const dates = [
  { title: "首次参与日期", dataIndex: "first_work_date", width: 130, render: (value: string | null) => value || "—" },
  { title: "最近参与日期", dataIndex: "last_work_date", width: 130, render: (value: string | null) => value || "—" },
];

type ExternalPeopleFilters = {
  projectId?: number;
  projectLabel?: string;
  search: string;
  current_only: boolean;
  offset: number;
};

const DEFAULT_EXTERNAL_FILTERS: ExternalPeopleFilters = {
  projectId: undefined,
  projectLabel: undefined,
  search: "",
  current_only: true,
  offset: 0,
};
const EXTERNAL_URL_PARAMS = ["project_id"] as const;

function parsePositiveId(raw: string | null): number | undefined {
  const num = Number(raw);
  return Number.isSafeInteger(num) && num > 0 ? num : undefined;
}

function normalizeExternalFilters(raw: unknown, fallback: ExternalPeopleFilters): ExternalPeopleFilters {
  if (!raw || typeof raw !== "object") return fallback;
  const candidate = raw as Partial<ExternalPeopleFilters>;
  const projectId =
    typeof candidate.projectId === "number" && Number.isSafeInteger(candidate.projectId) && candidate.projectId > 0
      ? candidate.projectId
      : undefined;
  return {
    projectId,
    projectLabel: projectId && typeof candidate.projectLabel === "string" && candidate.projectLabel ? candidate.projectLabel : undefined,
    search: typeof candidate.search === "string" ? candidate.search : "",
    current_only: typeof candidate.current_only === "boolean" ? candidate.current_only : true,
    offset: typeof candidate.offset === "number" && Number.isInteger(candidate.offset) && candidate.offset >= 0 ? candidate.offset : 0,
  };
}

function clearExternalProjectQueryParam() {
  if (typeof window === "undefined") return;
  const params = new URLSearchParams(window.location.search);
  if (!params.has("project_id")) return;
  params.delete("project_id");
  const nextSearch = params.toString();
  const nextUrl = window.location.pathname + (nextSearch ? `?${nextSearch}` : "") + window.location.hash;
  window.history.replaceState(window.history.state, "", nextUrl);
}

export function ExternalPeoplePage({ navigate }: { navigate: (path: string) => void }) {
  const [filters, setFilters, resetFilters] = useUrlSyncedPersistedState<ExternalPeopleFilters>({
    slotKey: "hr.externalPeople",
    defaultValue: DEFAULT_EXTERNAL_FILTERS,
    ownedParams: EXTERNAL_URL_PARAMS,
    hasExplicitUrl: (params) => parsePositiveId(params.get("project_id")) !== undefined,
    readFromUrl: (params, fallback) => ({
      ...fallback,
      projectId: parsePositiveId(params.get("project_id")),
      projectLabel: undefined,
      offset: 0,
    }),
    writeToUrl: () => {},
    normalize: normalizeExternalFilters,
    mirrorUrl: false,
  });
  const { projectId, projectLabel, search, current_only, offset } = filters;
  const [projectSearch, setProjectSearch] = useState("");
  const [pickerOpened, setPickerOpened] = useState(false);
  const projects = useResource(useCallback(async (signal: AbortSignal) =>
    pickerOpened ? (await api.projects({ search: projectSearch, offset: 0, limit: 30 }, signal)).items : [],
  [pickerOpened, projectSearch]), { refreshOnPermissionsChanged: true });
  const query = useMemo(() => ({ search, current_only, offset, limit: 20 }), [search, current_only, offset]);
  const state = useResource(useCallback(async (signal: AbortSignal) => ({
    ...await externalPeopleApi.list({ ...query, ...(projectId ? { project_id: projectId } : {}) }, signal),
    query,
    projectId,
  }), [query, projectId]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true, preserveDataOnError: true });
  const handleClampPage = useCallback((nextPage: number) => {
    const nextOffset = (nextPage - 1) * 20;
    setFilters(prev => (prev.offset === nextOffset ? prev : { ...prev, offset: nextOffset }));
  }, [setFilters]);
  useClampPage(state.data?.count, Math.floor(offset / 20) + 1, 20, handleClampPage);
  const currentProjectsAvailable = query.current_only && state.data?.query === query &&
    state.data.projectId === projectId && !state.loading && !state.error;
  const projectOptions = useMemo(() => {
    const loaded = (projects.data ?? []).map(project => ({ value: project.project_id, label: project.project_name }));
    if (projectId && projectLabel && !loaded.some(option => option.value === projectId)) {
      return [{ value: projectId, label: projectLabel }, ...loaded];
    }
    return loaded;
  }, [projects.data, projectId, projectLabel]);
  return <EntityListPage title="外部人员库" showHeader={false} className="erp-sticky-list" filters={<FilterPanel>
    <ControlledSearchInput
      aria-label="搜索外部人员"
      placeholder="人员编号或来源姓名"
      maxLength={128}
      value={search}
      onSearch={nextSearch => setFilters(prev => ({ ...prev, search: nextSearch, offset: 0 }))}
    />
    <Segmented aria-label="人员范围" options={["当前在项", "参与历史"]} value={query.current_only ? "当前在项" : "参与历史"}
      onChange={value => setFilters(previous => ({ ...previous, current_only: value === "当前在项", offset: 0 }))} />
    <Select aria-label="筛选项目" placeholder="全部项目" allowClear showSearch filterOption={false}
      style={{ minWidth: 200 }} value={projectId} onOpenChange={open => { if (open) setPickerOpened(true); }} onSearch={setProjectSearch}
      loading={pickerOpened && projects.loading} notFoundContent={projects.error ? "项目读取失败" : "无匹配项目"}
      options={projectOptions}
      labelRender={({ value, label }) => label ?? (value === projectId && projectLabel ? projectLabel : `项目 #${value}`)}
      onChange={(value, option) => {
        if (value === undefined) clearExternalProjectQueryParam();
        const pickedLabel = Array.isArray(option) ? undefined : option?.label;
        setFilters(previous => ({
          ...previous,
          projectId: value,
          projectLabel: typeof pickedLabel === "string" ? pickedLabel : undefined,
          offset: 0,
        }));
      }} />
    <Button onClick={() => {
      clearExternalProjectQueryParam();
      setProjectSearch("");
      resetFilters();
    }}>重置筛选</Button>
    <Button onClick={state.reload} loading={state.loading}>刷新名单</Button>
    {state.data && !state.loading && !state.error && <Typography.Text type="secondary">
      {current_only ? "当前在项" : "参与历史"} · 共 {state.data.count} 人
    </Typography.Text>}
  </FilterPanel>}>
    {state.data && state.error && <Alert type="warning" title="名单刷新失败，显示上次结果"
      action={<Button onClick={state.reload}>重试</Button>} />}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<ExternalPersonRow> sticky bordered rowKey="id" dataSource={state.data.items} scroll={{ x: 1160 }}
      pagination={{ current: Math.floor(query.offset / query.limit) + 1, pageSize: query.limit, total: state.data.count, showSizeChanger: false, onChange: page => setFilters(value => ({ ...value, offset: (page - 1) * 20 })) }}
      columns={[
        { title: "人员编号", dataIndex: "subject_code", width: 240, render: (value, row) => <Button type="link" style={{ paddingInline: 0, height: "auto", whiteSpace: "normal", textAlign: "left" }} onClick={() => navigate(`/external-people/${row.id}`)}>{value}</Button> },
        { title: "来源姓名", dataIndex: "display_name", width: 120 },
        { title: "身份状态", dataIndex: "identity_status", width: 100, render: identityLabel },
        { title: '项目核对', width: 140, render: (_, row) => row.relation_review_state === 'PENDING_REVIEW' ? <Tag color="orange">项目关系冲突待核对</Tag> : '正常' },
        { title: "参与项目", dataIndex: "projects", width: 300, render: (projects: ExternalPersonRow["projects"]) => {
          if (currentProjectsAvailable) {
            const project = projects[0];
            if (!project || projects.length !== 1 || !Number.isSafeInteger(project.project_id) || project.project_id < 1)
              return "暂无明确的当前项目";
            return <Button type="link" style={{ paddingInline: 0, height: "auto", whiteSpace: "normal", textAlign: "left" }} onClick={() => navigate(`/projects/${project.project_id}/external-metrics`)}>
              {project.project_code} {project.project_name} · 产量
            </Button>;
          }
          return projects.map(project => `${project.project_code} ${project.project_name}`).join("、") || "—";
        } },
        ...dates,
      ]} />}
  </EntityListPage>;
}

export function ExternalPersonDetail({ id, navigate, manageEnabled = false }: { id: number; navigate: (path: string) => void; manageEnabled?: boolean }) {
  const state = useResource(useCallback((signal: AbortSignal) => externalPeopleApi.detail(id, signal), [id]), { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <DetailContent key={`${id}:${state.data.version}:${manageEnabled}:${state.data.can_manage}`} person={state.data} navigate={navigate} manageEnabled={manageEnabled} reload={state.reload} deny={state.deny} />;
}

function DetailContent({ person, navigate, manageEnabled, reload, deny }: { person: ExternalPerson; navigate: (path: string) => void; manageEnabled: boolean; reload: () => void; deny: (error: Error) => void }) {
  const [command, setCommand] = useState<Command>();
  const [factIds, setFactIds] = useState<number[]>([]);
  const canManage = manageEnabled && person.can_manage;
  const canVerify = canManage && person.can_verify;
  const canMerge = canManage && person.can_merge;
  const canSplit = canManage && person.can_split;
  const commandAllowed = command === 'project_conflict' ? person.can_resolve_project_conflict : command === "verify" ? canVerify : command === "link" ? canMerge : canSplit;
  const id = person.id;
  return <Flex vertical gap={20}>
    <DetailPageHeader title={person.display_name} back={{ label: "返回外部人员库", onClick: () => navigate("/external-people") }}
      actions={canManage && <Space wrap>{canVerify && <Button onClick={() => setCommand("verify")}>核实身份</Button>}{canMerge && <Button onClick={() => setCommand("link")}>关联档案</Button>}{canSplit && <Button disabled={!factIds.length} onClick={() => setCommand("split")}>拆分同名人员</Button>}</Space>} />
    <Alert type="info" showIcon title="同源同名仅表示来源身份；不同来源默认独立。核实和拆分需人工核对，后续同名记录仍需确认。" />
    {person.relation_review_state === 'PENDING_REVIEW' && <Alert type="warning" title="项目关系冲突待核对" description="请核对实际在项项目与来源依据。确认后结束其他当前关系，历史产出保留。" action={person.can_resolve_project_conflict && <Button onClick={() => setCommand('project_conflict')}>核对当前项目</Button>} />}
    <Descriptions bordered column={{ xs: 1, sm: 2, lg: 3 }} items={[
      { key: "code", label: "人员编号", children: person.subject_code },
      { key: "status", label: "身份状态", children: identityLabel(person.identity_status) },
      { key: "position", label: "公司职位", children: "—" },
      { key: "first", label: "首次参与日期", children: person.first_work_date || "—" },
      { key: "last", label: "最近参与日期", children: person.last_work_date || "—" },
      { key: "projects", label: "参与项目", children: person.projects.map(project => `${project.project_code} ${project.project_name}`).join("、") },
    ]} />
    <section aria-label="来源身份"><Typography.Title level={5}>来源身份</Typography.Title>
      <Table bordered rowKey="id" dataSource={person.sources} scroll={{ x: 700 }} pagination={{ pageSize: 10, hideOnSinglePage: true }} columns={[
        { title: "项目", dataIndex: "project_name" }, { title: "来源", dataIndex: "source_name" }, { title: "来源标识", dataIndex: "logical_source_id" },
      ]} />
    </section>
    <FactHistory key={`${id}:${person.version}`} id={id} canManage={Boolean(canSplit)} factIds={factIds} onSelect={setFactIds} onDenied={deny} />
    {command && commandAllowed && <ExternalPersonCommand key={`${id}:${command}`} command={command} person={person} factIds={factIds} onClose={() => setCommand(undefined)} onDenied={deny} onChanged={next => { setCommand(undefined); setFactIds([]); if (next.id !== id) navigate(`/external-people/${next.id}`); else reload(); }} />}
  </Flex>;
}

function FactHistory({ id, canManage, factIds, onSelect, onDenied }: { id: number; canManage: boolean; factIds: number[]; onSelect: (ids: number[]) => void; onDenied: (error: Error) => void }) {
  const [offset, setOffset] = useState(0);
  const state = useResource(useCallback((signal: AbortSignal) => externalPeopleApi.facts(id, offset, signal), [id, offset]), { refreshOnPermissionsChanged: true });
  useEffect(() => {
    if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied(state.error);
  }, [state.error, onDenied]);
  return <section aria-label="产出参与历史"><Typography.Title level={5}>产出参与历史</Typography.Title>
    {canManage && <Typography.Paragraph type="secondary">选择需要拆分的明确产出记录，已选 {factIds.length} 条。</Typography.Paragraph>}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table bordered rowKey="id" dataSource={state.data.items} scroll={{ x: 700 }}
      rowSelection={canManage ? { selectedRowKeys: factIds, preserveSelectedRowKeys: true, onChange: keys => onSelect(keys.map(Number)) } : undefined}
      pagination={{ current: offset / 20 + 1, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: page => setOffset((page - 1) * 20) }}
      columns={[{ title: "记录编号", dataIndex: "id" }, { title: "项目", render: (_, row) => `${row.project_code} ${row.project_name}` }, { title: "参与日期", dataIndex: "work_date" }, { title: "工作类型", dataIndex: "work_type" }, { title: "来源记录", dataIndex: "source_record_key" }]} />}
  </section>;
}
