import { Component, type ErrorInfo, type ReactNode } from "react";
import { Button, Result, Space } from "antd";
import { isChunkLoadError, tryReloadOnceForStaleChunk } from "../runtime/chunkRecovery";

export interface AppErrorBoundaryProps {
  children: ReactNode;
  scope?: "route" | "app";
  resetKey?: string;
  onRetry?: () => void;
  onReload?: () => void;
  reloadForStaleChunk?: () => boolean;
}

interface AppErrorBoundaryState {
  error: Error | null;
  prevResetKey?: string;
}

/**
 * Catches rendering and lazy-loading errors across route and app boundaries
 * so an unexpected failure never leaves the viewport blank.
 */
export class AppErrorBoundary extends Component<AppErrorBoundaryProps, AppErrorBoundaryState> {
  state: AppErrorBoundaryState = { error: null, prevResetKey: this.props.resetKey };

  static getDerivedStateFromError(error: Error): Partial<AppErrorBoundaryState> {
    return { error };
  }

  static getDerivedStateFromProps(
    props: AppErrorBoundaryProps,
    state: AppErrorBoundaryState,
  ): Partial<AppErrorBoundaryState> | null {
    if (props.resetKey !== state.prevResetKey) {
      return { error: null, prevResetKey: props.resetKey };
    }
    return null;
  }

  componentDidCatch(error: Error, errorInfo: ErrorInfo): void {
    console.error("[AppErrorBoundary]", error, errorInfo);
    if (isChunkLoadError(error)) {
      const triggerReload = this.props.reloadForStaleChunk ?? (() => tryReloadOnceForStaleChunk());
      triggerReload();
    }
  }

  private handleRetry = () => {
    this.setState({ error: null });
    this.props.onRetry?.();
  };

  private handleReload = () => {
    const reload = this.props.onReload ?? (() => window.location.reload());
    reload();
  };

  render(): ReactNode {
    if (!this.state.error) {
      return this.props.children;
    }

    const chunkError = isChunkLoadError(this.state.error);
    const scope = this.props.scope ?? "route";

    return (
      <div
        role="alert"
        style={{ padding: scope === "app" ? "48px 24px" : "24px 0" }}
      >
        {chunkError ? (
          <Result
            status="warning"
            title="系统已更新，请刷新页面获取最新版本"
            subTitle="当前页面资源已失效或暂时无法加载，刷新页面即可恢复。"
            extra={
              <Button type="primary" onClick={this.handleReload}>
                立即刷新
              </Button>
            }
          />
        ) : (
          <Result
            status="error"
            title="页面加载出现异常"
            subTitle="渲染当前内容时发生意外错误，请尝试重试或刷新页面。"
            extra={
              <Space>
                <Button type="primary" onClick={this.handleRetry}>
                  重试
                </Button>
                <Button onClick={this.handleReload}>刷新页面</Button>
              </Space>
            }
          />
        )}
      </div>
    );
  }
}
