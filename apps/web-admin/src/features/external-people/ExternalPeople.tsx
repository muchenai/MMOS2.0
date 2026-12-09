import { useCallback, useEffect, useState } from "react";
import { DetailPageHeader, EntityListPage, FilterPanel } from "@mmos/ui";
import { Alert, Button, Descriptions, Flex, Input, Segmented, Select, Space, Table, Typography, Tag } from "antd";
import { api, ApiError } from "../projects/api";
import { ResourceState } from "../projects/ResourceState";
import { useResource } from "../projects/useResource";
import { externalPeopleApi, type ExternalPerson, type ExternalPersonRow } from "./api";
import { ExternalPersonCommand, type Command } from "./ExternalPersonCommand";
import { usePersistedListState } from "../../shared/navigation/listFilterPersistence";

const identityLabel = (value: string) => value === "VERIFIED" ? "已核实" : value === "MERGED" ? "已关联" : value === "UNVERIFIED" ? "未核实" : "—";
const dates = [
  { title: "首次参与日期", dataIndex: "first_work_date", width: 130, render: (value: string | null) => value || "—" },
  { title: "最近参与日期", dataIndex: "last_work_date", width: 130, render: (value: string | null) => value || "—" },
];

type ExternalPeoplePersistedState = {
  search: string;
  current_only: boolean;
  offset: number;
  limit: number;
  projectId?: number;
};

export function ExternalPeoplePage({ navigate }: { navigate: (path: string) => void }) {
  const urlProjectId = Number(new URLSearchParams(window.location.search).get("project_id")) || undefined;
  const [persisted, setPersisted, resetPersisted] = usePersistedListState<ExternalPeoplePersistedState>(
    "hr:external-people",
    { search: "", current_only: true, offset: 0, limit: 20 },
    {
      externalOverride: urlProjectId
        ? { search: "", current_only: true, offset: 0, limit: 20, projectId: urlProjectId }
        : undefined,
    },
  );
  const { projectId, search, current_only, offset, limit } = persisted;
  const [searchInput, setSearchInput] = useState(search);
  const [projectSearch, setProjectSearch] = useState("");
  const [pickerOpened, setPickerOpened] = useState(false);
  const projects = useResource(useCallback(async (signal: AbortSignal) =>
    pickerOpened ? (await api.projects({ search: projectSearch, offset: 0, limit: 30 }, signal)).items : [],
  [pickerOpened, projectSearch]), { refreshOnPermissionsChanged: true });
  const state = useResource(useCallback(async (signal: AbortSignal) => ({
    ...await externalPeopleApi.list({ search, current_only, offset, limit, ...(projectId ? { project_id: projectId } : {}) }, signal),
    query: { search, current_only, offset, limit },
    projectId,
  }), [search, current_only, offset, limit, projectId]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true, preserveDataOnError: true });
  const currentProjectsAvailable = current_only &&
    state.data?.query.search === search &&
    state.data?.query.current_only === current_only &&
    state.data?.query.offset === offset &&
    state.data?.projectId === projectId && !state.loading && !state.error;
  return <EntityListPage title="外部人员库" showHeader={false} filters={<FilterPanel>
    <Input.Search aria-label="搜索外部人员" placeholder="人员编号或来源姓名" maxLength={128} value={searchInput} allowClear onChange={event => { const value = event.target.value; setSearchInput(value); if (!value && search) setPersisted(prev => ({ ...prev, search: "", offset: 0 })); }} onSearch={value => setPersisted(prev => ({ ...prev, search: value, offset: 0 }))} />
    <Segmented aria-label="人员范围" options={["当前在项", "参与历史"]} value={current_only ? "当前在项" : "参与历史"}
      onChange={value => setPersisted(previous => ({ ...previous, current_only: value === "当前在项", offset: 0 }))} />
    <Select aria-label="筛选项目" placeholder="全部项目" allowClear showSearch filterOption={false}
      style={{ minWidth: 200 }} value={projectId} onOpenChange={open => { if (open) setPickerOpened(true); }} onSearch={setProjectSearch}
      loading={pickerOpened && projects.loading} notFoundContent={projects.error ? "项目读取失败" : "无匹配项目"}
      options={(projects.data ?? []).map(project => ({ value: project.project_id, label: project.project_name }))}
      labelRender={({ value, label }) => label ?? `项目 #${value}`}
      onChange={value => setPersisted(previous => ({ ...previous, projectId: value, offset: 0 }))} />
    <Button onClick={() => {
      setSearchInput("");
      setProjectSearch("");
      resetPersisted();
    }}>重置筛选</Button>
    <Button onClick={state.reload} loading={state.loading}>刷新名单</Button>
    {state.data && !state.loading && !state.error && <Typography.Text type="secondary">
      {current_only ? "当前在项" : "参与历史"} · 共 {state.data.count} 人
    </Typography.Text>}
  </FilterPanel>}>
    {state.data && state.error && <Alert type="warning" title="名单刷新失败，显示上次结果"
      action={<Button onClick={state.reload}>重试</Button>} />}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<ExternalPersonRow> sticky bordered rowKey="id" dataSource={state.data.items} scroll={{ x: 1160 }}
      pagination={{ current: offset / limit + 1, pageSize: limit, total: state.data.count, showSizeChanger: false, onChange: page => setPersisted(value => ({ ...value, offset: (page - 1) * value.limit })) }}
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
