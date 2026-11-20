import { personName } from "../../shared/presentation/personName";
import { useCallback, useRef, useState } from "react";
import { useStickyStack } from "@mmos/ui";
import { Button, Flex, Input, Table } from "antd";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { permissionApi, type State } from "./api";

const historyLayers = [":scope > .authorization-history-filter"];

export function AuthorizationHistory({ kind, onEvent }: { kind: "legacy" | "events" | "archives"; onEvent?: (row: State["events"][number]) => void }) {
  const list = useRef<HTMLDivElement>(null);
  useStickyStack(list, historyLayers);
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const loader = useCallback(async (signal: AbortSignal) => ({ kind, page: await permissionApi[kind](search, offset, signal) }), [kind, search, offset]);
  const state = useResource(loader);
  const changeSearch = (value: string) => { setSearch(value); setOffset(0); state.reload(); };
  const pagination = { current: offset / 50 + 1, pageSize: 50, total: state.data?.page.count ?? 0, showSizeChanger: false, showTotal: (total: number) => `共 ${total} 条`, onChange: (page: number) => { setOffset((page - 1) * 50); state.reload(); } };
  return <Flex ref={list} vertical gap="small" style={{ width: "100%" }}>
    <div className="authorization-history-filter"><Input.Search aria-label={kind === "legacy" ? "搜索当前兼容授权" : kind === "archives" ? "搜索已删除授权" : "筛选变更记录"} placeholder={kind === "legacy" ? "搜索账号、姓名或工号" : "搜索操作者、动作或原因"} value={search} onChange={(e) => changeSearch(e.target.value)} style={{ maxWidth: 380 }} /></div>
    {state.error && <ResourceState error={state.error} reload={state.reload} />}
    {kind === "legacy" ? <Table sticky rowKey="user_id" loading={state.loading} dataSource={state.data?.page.items as State["legacy"] | undefined} pagination={pagination} scroll={{ x: 700 }} columns={[
      { title: "姓名", dataIndex: "display_name", render: personName }, { title: "状态", render: (_, row) => <EnumTag domain="account" value={row.is_active ? "ACTIVE" : "INACTIVE"} /> },
      { title: "超级管理员", render: (_, row) => row.is_superuser ? "是" : "否" }, { title: "当前 Django 角色", render: (_, row) => row.groups.join("、") || "无" }, { title: "当前 Django 权限", render: (_, row) => row.permissions.join("、") || "无" },
    ]} /> : <Table sticky rowKey="id" loading={state.loading} dataSource={state.data?.page.items as State["events"] | undefined} pagination={pagination} scroll={{ x: 750 }} columns={[
      { title: "时间", dataIndex: "created_at", render: formatDateTime }, { title: "操作者", dataIndex: "actor_name", render: personName }, { title: "动作", dataIndex: "action" }, { title: "对象 ID", dataIndex: "object_id" }, { title: "原因", dataIndex: "reason" }, { title: "详情", render: (_, row) => <Button onClick={() => onEvent?.(row)}>{kind === "archives" ? "原始配置" : "变更前后"}</Button> },
    ]} />}
  </Flex>;
}
