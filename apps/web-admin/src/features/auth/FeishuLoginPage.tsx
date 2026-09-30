import { Alert, Button, Card, Space, Spin, Typography } from "antd";
import { PRODUCT_NAME } from "../../shared/brand";
import { loginErrorMessage } from "./auth-errors";
import type { Session } from "./useAuthSession";

interface Props {
  loading: boolean;
  session: Session | null;
  error: string;
  onLogin: () => void;
  onRetry: () => void;
}

export function FeishuLoginPage({
  loading,
  session,
  error,
  onLogin,
  onRetry,
}: Props) {
  const callbackError = loginErrorMessage(
    new URLSearchParams(window.location.search).get("error"),
  );
  return (
    <main className="login-page">
      <Card className="login-card">
        <Space orientation="vertical" size={24} style={{ width: "100%" }}>
          <img className="login-brand" src="/logo.svg" alt={`${PRODUCT_NAME} 标志`} />
          <div>
            <Typography.Title level={1}>{PRODUCT_NAME}</Typography.Title>
            <Typography.Paragraph type="secondary">
              企业经营管理平台
            </Typography.Paragraph>
          </div>
          {loading ? (
            <Space role="status">
              <Spin />
              <span>正在检查登录状态</span>
            </Space>
          ) : (
            <>
              {(error || callbackError) && (
                <Alert type="error" showIcon title={error || callbackError} />
              )}
              {session?.configured && session.sso_enabled ? (
                <Button block size="large" type="primary" onClick={onLogin}>
                  使用飞书登录
                </Button>
              ) : (
                <Alert
                  type="info"
                  showIcon
                  title={session ? "飞书登录暂未开放" : "登录服务暂时不可用"}
                  description="请联系管理员，或稍后重试。"
                />
              )}
              <Button block onClick={onRetry}>
                重新检查登录状态
              </Button>
            </>
          )}
          <Typography.Text type="secondary">
            使用公司飞书账号登录，系统将匹配员工编号和已开通的访问权限。
          </Typography.Text>
        </Space>
      </Card>
    </main>
  );
}
