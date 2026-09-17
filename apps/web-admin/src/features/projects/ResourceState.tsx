import { Alert, Button } from "antd";
import { PageState } from "@enterprise-erp/ui";
import { ApiError } from "./api";

export function ResourceState({
  error,
  reload,
}: {
  error?: Error;
  reload: () => void;
}) {
  if (!error) return <PageState state="loading" />;
  return (
    <Alert
      type="error"
      showIcon
      title={
        error instanceof ApiError && [401, 403, 404].includes(error.status)
          ? "当前无权访问或记录不存在，已清除页面资料。"
          : error.message
      }
      action={<Button onClick={reload}>刷新</Button>}
    />
  );
}
