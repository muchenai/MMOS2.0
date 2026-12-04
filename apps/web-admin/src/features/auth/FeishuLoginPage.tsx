import { useEffect, useState } from "react";
import { Alert, Button, Card, Typography } from "antd";
import { PRODUCT_NAME } from "../../shared/brand";
import { loginErrorMessage } from "./auth-errors";
import type { Session } from "./useAuthSession";
import "./FeishuLoginPage.css";

interface Props {
  loading: boolean;
  session: Session | null;
  error: string;
  onLogin: () => void;
}

const SILENT_SESSION_GRACE_MS = 180;

function FeishuMark() {
  return (
    <svg
      className="login-feishu-icon"
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
    >
      <path
        d="M4.2 5.4L12.6 9.8L10.3 13.7L4.2 5.4Z"
        fill="rgba(255, 255, 255, 0.96)"
      />
      <path
        d="M19.8 6.8L11.2 14.4L14.5 19.2L19.8 6.8Z"
        fill="rgba(255, 255, 255, 0.84)"
      />
      <path
        d="M4.2 5.4L10.3 13.7L14.5 19.2L6.8 14.9L4.2 5.4Z"
        fill="#7CE8F4"
      />
    </svg>
  );
}

export function FeishuLoginPage({ loading, session, error, onLogin }: Props) {
  const callbackError = loginErrorMessage(
    new URLSearchParams(window.location.search).get("error"),
  );
  const displayError = error || callbackError;
  const immediateVisible =
    !loading || window.location.pathname === "/login" || Boolean(displayError);
  const [graceElapsed, setGraceElapsed] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (immediateVisible) return;
    const timer = window.setTimeout(
      () => setGraceElapsed(true),
      SILENT_SESSION_GRACE_MS,
    );
    return () => window.clearTimeout(timer);
  }, [immediateVisible]);

  useEffect(() => {
    const resetSubmitting = () => setSubmitting(false);
    window.addEventListener("pageshow", resetSubmitting);
    return () => window.removeEventListener("pageshow", resetSubmitting);
  }, []);

  const showCard = immediateVisible || graceElapsed;
  const ssoUnavailable = Boolean(
    session && (!session.configured || !session.sso_enabled),
  );

  const handleLogin = () => {
    if (submitting) return;
    setSubmitting(true);
    onLogin();
  };

  return (
    <main className="login-page">
      <div className="login-ribbons" aria-hidden="true" />
      {showCard && (
        <Card className="login-card" variant="outlined">
          <div className="login-card-accent" aria-hidden="true" />
          <div className="login-card-body">
            <div className="login-brand-tile">
              <img
                className="login-brand"
                src="/brand/mmos-2.0-icon.svg"
                alt={`${PRODUCT_NAME} 标志`}
              />
            </div>
            <div className="login-title-row">
              <Typography.Title level={1} className="login-title">
                {PRODUCT_NAME}
              </Typography.Title>
              <span className="login-version-pill" aria-hidden="true">
                2.0
              </span>
            </div>
            {displayError && (
              <Alert
                className="login-alert"
                type="error"
                showIcon
                title={displayError}
              />
            )}
            {ssoUnavailable ? (
              <Alert
                className="login-alert"
                type="info"
                showIcon
                title="飞书登录暂未开放"
                description="请联系管理员，或稍后重试。"
              />
            ) : (
              <Button
                className="login-sso-button"
                block
                size="large"
                type="primary"
                loading={submitting}
                icon={submitting ? undefined : <FeishuMark />}
                onClick={handleLogin}
              >
                {submitting ? "正在前往飞书授权…" : "使用飞书登录"}
              </Button>
            )}
          </div>
        </Card>
      )}
    </main>
  );
}
