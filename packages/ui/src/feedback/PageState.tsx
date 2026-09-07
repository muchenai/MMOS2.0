import type { ReactNode } from "react";
import { Alert, Empty, Result, Skeleton } from "antd";

export type PageStateKind =
  | "loading"
  | "empty"
  | "error"
  | "forbidden"
  | "conflict"
  | "partial-success";

const titles: Record<PageStateKind, string> = {
  loading: "正在加载",
  empty: "暂无数据",
  error: "读取失败，请重试",
  forbidden: "对象不存在或当前账号无权访问",
  conflict: "数据已更新，请刷新后重试",
  "partial-success": "部分操作已完成，请核对未完成项",
};

export function PageState({
  state,
  description,
  action,
}: {
  state: PageStateKind;
  description?: string;
  action?: ReactNode;
}) {
  if (state === "loading")
    return (
      <div aria-busy="true" aria-label={titles.loading}>
        <Skeleton active paragraph={{ rows: 5 }} />
      </div>
    );
  if (state === "empty")
    return <Empty description={description ?? titles.empty}>{action}</Empty>;
  if (state === "partial-success")
    return (
      <Alert
        type="warning"
        showIcon
        title={titles[state]}
        description={description}
        action={action}
      />
    );
  return (
    <Result
      status={
        state === "forbidden"
          ? "403"
          : state === "conflict"
            ? "warning"
            : "error"
      }
      title={titles[state]}
      subTitle={state === "forbidden" ? undefined : description}
      extra={action}
    />
  );
}
