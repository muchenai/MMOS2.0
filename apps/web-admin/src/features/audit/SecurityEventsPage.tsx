import { useCallback, useEffect, useState } from "react";
import { Button, Table } from "antd";
import { EntityListPage, PageState } from "@enterprise-erp/ui";
import type { components } from "@enterprise-erp/api-client";
import { erpApi } from "../../shared/api/client";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { CodeValue } from "../../shared/presentation/DataValue";
import { formatDateTime } from "../../shared/presentation/dateTime";

type Event = components["schemas"]["SecurityEvent"];
const labels: Record<string, string> = {
  login_started: "发起登录",
  login_succeeded: "登录成功",
  login_failed: "登录失败",
  logout: "退出登录",
  session_revoked: "会话失效",
  access_provisioned: "开通访问",
  access_disabled: "停用访问",
};

export function SecurityEventsPage() {
  const [items, setItems] = useState<Event[]>([]);
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [state, setState] = useState<
    "ready" | "loading" | "error" | "forbidden"
  >("loading");
  const [retry, setRetry] = useState(0);
  const reload = useCallback(() => setRetry((value) => value + 1), []);
  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      setState("loading");
      try {
        const { data, response } = await erpApi.GET(
          "/api/v1/audit/security-events",
          {
            params: { query: { page } },
            signal: controller.signal,
          },
        );
        if (controller.signal.aborted) return;
        if (response.status === 403) {
          setState("forbidden");
          return;
        }
        if (!response.ok || !data) throw new Error("load");
        setItems(data.items);
        setTotal(data.total);
        setState("ready");
      } catch {
        if (!controller.signal.aborted) setState("error");
      }
    }
    void load();
    return () => controller.abort();
  }, [page, retry]);
  return (
    <EntityListPage
      title="安全审计"
      description="登录与授权操作记录，仅展示权限范围内的事件。"
      actions={<Button onClick={reload}>刷新</Button>}
    >
      {state !== "ready" ? (
        <PageState
          state={state}
          action={
            state === "error" ? (
              <Button onClick={reload}>重试</Button>
            ) : undefined
          }
        />
      ) : (
        <Table<Event>
          rowKey="id"
          dataSource={items}
          scroll={{ x: 680 }}
          pagination={{
            current: page,
            pageSize: 20,
            total,
            onChange: setPage,
            showSizeChanger: false,
          }}
          columns={[
            {
              title: "时间",
              dataIndex: "created_at",
              render: formatDateTime,
            },
            {
              title: "操作人 ID",
              dataIndex: "actor_id",
              render: (value: number | null) => value ?? "未认证/运维",
            },
            {
              title: "目标用户 ID",
              dataIndex: "target_user_id",
              render: (value: number | null) => value ?? "—",
            },
            {
              title: "操作",
              dataIndex: "action",
              render: (value: string) => labels[value] ?? value,
            },
            {
              title: "结果",
              dataIndex: "outcome",
              render: (value: string) => <EnumTag domain="auditOutcome" value={value} />,
            },
            { title: "追踪编号", dataIndex: "request_id", ellipsis: true, render: (value: string) => <CodeValue value={value} /> },
          ]}
        />
      )}
    </EntityListPage>
  );
}
