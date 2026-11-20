import { Alert, Button } from "antd";
import { PageState } from "@mmos/ui";
import { ApiError } from "./api";

export function ResourceState({
  error,
  reload,
  errorTitle,
}: {
  error?: Error;
  reload: () => void;
  errorTitle?: string;
}) {
  if (!error) return <PageState state="loading" />;
  if (error instanceof ApiError && error.status === 401)
    return <Alert type="warning" showIcon title="登录已失效，请重新登录。完成登录后再打开此页面。" description="已清除页面资料。" />;
  if (error instanceof ApiError && error.status === 409)
    return <PageState state="conflict" action={<Button onClick={reload}>刷新数据</Button>} />;
  return (
    <Alert
      type="error"
      showIcon
      title={
        error instanceof ApiError && [403, 404].includes(error.status)
          ? "当前无权访问或记录不存在，已清除页面资料。"
          : errorTitle ?? error.message
      }
      action={<Button onClick={reload}>重试</Button>}
    />
  );
}
