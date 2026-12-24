import { personName } from "../../shared/presentation/personName";
import { useCallback, useRef } from "react";
import { useStickyStack } from "@mmos/ui";
import { Button, Flex, Space, Table } from "antd";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { useClampPage, usePersistedState } from "../../shared/navigation/usePersistedState";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { permissionApi, type State } from "./api";
import { AUTHORIZATION_ACTION_LABELS } from "./permissionHelpers";

const historyLayers = [":scope > .authorization-history-filter"];
const PAGE_SIZE = 50;

type HistoryViewState = { search: string; offset: number };
const INITIAL_HISTORY_STATE: HistoryViewState = { search: "", offset: 0 };

function normalizeHistoryState(raw: unknown, fallback: HistoryViewState): HistoryViewState {
  if (!raw || typeof raw !== "object") return fallback;
  const candidate = raw as Record<string, unknown>;
  const search = typeof candidate.search === "string" ? candidate.search : fallback.search;
  const offset = typeof candidate.offset === "number" && Number.isSafeInteger(candidate.offset) && candidate.offset >= 0
    ? candidate.offset
    : fallback.offset;
  return { search, offset };
}

function fallbackObjectLabel(row: State["events"][number]): string {
  if (row.object_label?.trim()) return row.object_label.trim();
  const afterCfg = (row.after as { configuration?: Record<string, unknown> } | undefined)?.configuration;
  const beforeCfg = (row.before as { configuration?: Record<string, unknown> } | undefined)?.configuration;
  const cfg = (afterCfg && Object.keys(afterCfg).length > 0 && !afterCfg.archived ? afterCfg : beforeCfg) ?? {};
  const personNames = row.person_names ?? {};
  const kind = typeof cfg.kind === "string" ? cfg.kind : "";
  if ((!kind && typeof cfg.name === "string" && cfg.name.trim()) || (kind === "role" && typeof cfg.name === "string" && cfg.name.trim())) {
    return `角色：${cfg.name.trim()}`;
  }
  if (kind === "exception") {
    const pid = typeof cfg.person_id === "number" ? cfg.person_id : undefined;
    const target = (pid != null ? personNames[pid] : undefined) || (typeof cfg.target === "string" ? cfg.target.trim() : "");
    const effect = cfg.effect === "deny" ? "明确禁止" : "额外授予";
    return target ? `${target}（${effect}）` : `人员例外（${effect}）`;
  }
  if (kind === "binding" || typeof cfg.target_type === "string") {
    const pid = typeof cfg.person_id === "number" ? cfg.person_id : undefined;
    const target = (typeof cfg.target === "string" && cfg.target.trim()) || (pid != null ? personNames[pid] : "");
    const role = typeof cfg.role === "string" ? cfg.role.trim() : "";
    if (target && role) return `${target} → ${role}`;
    if (target || role) return target || role;
  }
  if (kind === "batch_binding" && Array.isArray(cfg.bindings)) {
    return `批量授权（${cfg.bindings.length} 条）`;
  }
  return AUTHORIZATION_ACTION_LABELS[row.action] ?? `权限配置 #${row.object_id}`;
}

export function AuthorizationHistory({ kind, onEvent }: { kind: "legacy" | "events" | "archives"; onEvent?: (row: State["events"][number]) => void }) {
  const list = useRef<HTMLDivElement>(null);
  useStickyStack(list, historyLayers);
  const [historyState, setHistoryState, resetHistoryState] = usePersistedState<HistoryViewState>(
    `system.permissions.history.${kind}`,
    INITIAL_HISTORY_STATE,
    { normalize: normalizeHistoryState },
  );
  const { search, offset } = historyState;
  const loader = useCallback(async (signal: AbortSignal) => ({ kind, page: await permissionApi[kind](search, offset, signal) }), [kind, search, offset]);
  const state = useResource(loader);
  const changeSearch = useCallback((value: string) => {
    setHistoryState(prev => (prev.search === value && prev.offset === 0 ? prev : { search: value, offset: 0 }));
  }, [setHistoryState]);
  const changePage = useCallback((page: number) => {
    const nextOffset = (page - 1) * PAGE_SIZE;
    setHistoryState(prev => (prev.offset === nextOffset ? prev : { ...prev, offset: nextOffset }));
  }, [setHistoryState]);
  const currentPage = Math.floor(offset / PAGE_SIZE) + 1;
  useClampPage(state.data?.page.count, currentPage, PAGE_SIZE, changePage, state.data !== undefined);
  const pagination = { current: currentPage, pageSize: PAGE_SIZE, total: state.data?.page.count ?? 0, showSizeChanger: false, showTotal: (total: number) => `共 ${total} 条`, onChange: changePage };
  return <Flex ref={list} vertical gap="small" style={{ width: "100%" }}>
    <div className="authorization-history-filter">
      <Space wrap>
        <ControlledSearchInput
          aria-label={kind === "legacy" ? "搜索当前兼容授权" : kind === "archives" ? "搜索已删除授权" : "筛选变更记录"}
          placeholder={kind === "legacy" ? "搜索账号、姓名或工号" : "搜索操作者、动作或原因"}
          value={search}
          onDraftChange={changeSearch}
          onSearch={changeSearch}
          style={{ width: 320, maxWidth: "100%" }}
        />
        {search !== "" && <Button onClick={resetHistoryState}>清除条件</Button>}
      </Space>
    </div>
    {state.error && <ResourceState error={state.error} reload={state.reload} />}
    {kind === "legacy" ? <Table sticky rowKey="user_id" loading={state.loading} dataSource={state.data?.page.items as State["legacy"] | undefined} pagination={pagination} scroll={{ x: 700 }} columns={[
      { title: "姓名", dataIndex: "display_name", render: personName }, { title: "状态", render: (_, row) => <EnumTag domain="account" value={row.is_active ? "ACTIVE" : "INACTIVE"} /> },
      { title: "超级管理员", render: (_, row) => row.is_superuser ? "是" : "否" }, { title: "当前 Django 角色", render: (_, row) => row.groups.join("、") || "无" }, { title: "当前 Django 权限", render: (_, row) => row.permissions.join("、") || "无" },
    ]} /> : <Table sticky rowKey="id" loading={state.loading} dataSource={state.data?.page.items as State["events"] | undefined} pagination={pagination} scroll={{ x: 750 }} columns={[
      { title: "时间", dataIndex: "created_at", render: formatDateTime },
      { title: "操作者", dataIndex: "actor_name", render: personName },
      { title: "动作", dataIndex: "action", render: (value: string) => AUTHORIZATION_ACTION_LABELS[value] ?? value },
      { title: "变更对象", key: "object_label", render: (_, row) => fallbackObjectLabel(row) },
      { title: "原因", dataIndex: "reason" },
      { title: "详情", render: (_, row) => <Button onClick={() => onEvent?.(row)}>{kind === "archives" ? "原始配置" : "变更前后"}</Button> },
    ]} />}
  </Flex>;
}
