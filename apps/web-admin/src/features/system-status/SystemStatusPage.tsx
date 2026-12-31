import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Tag } from "antd";
import { PageHeader, PageState } from "@mmos/ui";
import { ApiError, type Capabilities, type Schema } from "../projects/api";
import { outputAttendanceAccess } from "../output-attendance/access";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { spaLinkProps } from "../../shared/navigation/spaLink";
import { runtimeStatus } from "./api";
import { componentSources, consistencyMessages, reasonLabel, stateLabels, versionVerdict } from "./presentation";
import "./system-status.css";
import { AttendanceTestClockPanel } from "../attendance-test-clock/AttendanceTestClock";

export function SystemStatusPage({ capabilities, navigate }: { capabilities: Capabilities; navigate?: (path: string) => void }) {
  const [data, setData] = useState<Schema["SystemRuntimeStatus"] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<"network" | "denied" | null>(null);
  const refreshRef = useRef<() => void>(() => undefined);
  const refresh = useCallback(() => refreshRef.current(), []);
  useEffect(() => {
    let disposed = false;
    let active: AbortController | null = null;
    let denied = false;
    async function load() {
      if (active || disposed || denied) return;
      const controller = new AbortController();
      active = controller;
      setLoading(true);
      try {
        const response = await runtimeStatus(controller.signal);
        if (disposed || controller.signal.aborted) return;
        setData(response);
        setError(null);
      } catch (failure) {
        if (disposed || controller.signal.aborted) return;
        if (failure instanceof ApiError && [401, 403].includes(failure.status)) {
          denied = true;
          setData(null);
          setError("denied");
        } else setError("network");
      } finally {
        if (!disposed) setLoading(false);
        active = null;
      }
    }
    refreshRef.current = () => { void load(); };
    if (document.visibilityState === "visible") void load();
    const timer = window.setInterval(() => { if (document.visibilityState === "visible") void load(); }, 30_000);
    const onVisible = () => { if (document.visibilityState === "visible") void load(); };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      disposed = true;
      active?.abort();
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
      refreshRef.current = () => undefined;
    };
  }, []);
  if (error === "denied") return <PageState state="forbidden" />;
  const access = outputAttendanceAccess(capabilities);
  const verdict = data ? versionVerdict(data, __MMOS_BUILD__.revision) : "unknown";
  const verdictLabels = {
    mismatch: "版本不一致，请刷新页面并检查部署",
    unknown: "版本未核实",
    match: "版本与配置一致",
  };
  return (
    <section className="system-status" aria-label="运行状态">
      <PageHeader
        title="运行状态"
        actions={<Button aria-label="刷新" onClick={refresh} loading={loading}>刷新</Button>}
      />
      <AttendanceTestClockPanel />
      {error === "network" && (
        <Alert type="warning" showIcon title={data ? "刷新失败，数据已过期，请重试" : "无法获取运行状态，请重试"} />
      )}
      {!data ? <PageState state={error ? "error" : "loading"} /> : (
        <>
          <p className="system-status-observed">
            服务端观测时间 {formatDateTime(data.checked_at)}{error && "（数据已过期）"}
          </p>
          <Alert
            showIcon
            type={verdict === "mismatch" ? "warning" : "info"}
            title={verdictLabels[verdict]}
          />
          {data.consistency_reasons.length > 0 && <p>{consistencyMessages(data).join("、")}</p>}
          <section aria-labelledby="runtime-versions">
            <h2 id="runtime-versions">版本观测</h2>
            <div className="system-status-table" role="region" aria-label="版本观测表" tabIndex={0}>
              <table>
                <thead>
                  <tr><th>来源</th><th>版本标识</th><th>配置版本</th><th>时间（北京时间）</th></tr>
                </thead>
                <tbody>
                  <tr>
                    <th scope="row">当前浏览器构建</th>
                    <td className="system-status-revision">{__MMOS_BUILD__.revision ?? "未知"}</td>
                    <td>—</td>
                    <td>构建于 {formatDateTime(__MMOS_BUILD__.builtAt)}</td>
                  </tr>
                  <tr>
                    <th scope="row">后端进程</th>
                    <td className="system-status-revision">{data.backend_revision ?? "未知"}</td>
                    <td>{data.config_version ?? "未知"}</td>
                    <td>{formatDateTime(data.checked_at)}</td>
                  </tr>
                  {data.components.filter(component => ["project_worker", "project_beat"].includes(component.key)).map(component => (
                    <tr key={component.key}>
                      <th scope="row">{/[A-Za-z0-9]$/.test(component.label) ? `${component.label} 版本` : `${component.label}版本`}</th>
                      <td className="system-status-revision">{component.revision ?? "未知"}</td>
                      <td>{component.config_version ?? "未知"}</td>
                      <td>{formatDateTime(component.observed_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
          <section aria-labelledby="runtime-components">
            <h2 id="runtime-components">组件状态</h2>
            <div className="system-status-table" role="region" aria-label="组件状态表" tabIndex={0}>
              <table>
                <thead>
                  <tr><th>组件</th><th>状态</th><th>说明</th><th>信号来源</th><th>观测时间</th></tr>
                </thead>
                <tbody>
                  {data.components.map(component => (
                    <tr key={component.key}>
                      <th scope="row">{component.label}</th>
                      <td>
                        <Tag color={component.state === "ready" ? "success" : component.state === "unavailable" ? "error" : "default"}>
                          {stateLabels[component.state]}
                        </Tag>
                      </td>
                      <td>{reasonLabel(component.reason_code)}</td>
                      <td>{component.reason_code?.startsWith("local_simulation_") ? "本地模拟心跳与任务结果" : componentSources[component.key] ?? "服务端观测"}</td>
                      <td>{formatDateTime(component.observed_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
          <section aria-labelledby="runtime-jobs">
            <h2 id="runtime-jobs">项目任务摘要</h2>
            <p>近24小时记录含已恢复或替换任务；出勤按读取任务计数。</p>
            <div className="system-status-table" role="region" aria-label="项目任务摘要表" tabIndex={0}>
              <table>
                <thead>
                  <tr>
                    <th>任务</th><th>观测状态</th><th>当前排队</th><th>当前运行中</th><th>近24小时失败</th>
                    <th>最近成功（24h）</th><th>最近失败（24h）</th><th>当前问题</th><th>观测时间</th>
                  </tr>
                </thead>
                <tbody>
                  {data.jobs.map(job => (
                    <tr key={job.key}>
                      <th scope="row">{job.label}</th>
                      <td>{stateLabels[job.state]}</td>
                      <td>{job.queued ?? "未知"}</td>
                      <td>{job.running ?? "未知"}</td>
                      <td>{job.failed ?? "未知"}</td>
                      <td>{formatDateTime(job.last_success_at)}</td>
                      <td>{formatDateTime(job.last_failure_at)}</td>
                      <td>{job.issues.length
                        ? job.issues.map(issue => `${reasonLabel(issue.code)} ${issue.count}`).join("、")
                        : job.state === "unknown" ? "未知" : "无"}</td>
                      <td>{formatDateTime(job.observed_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="system-status-links">
              {access.output && <a {...spaLinkProps("/outputs", navigate)}>查看产出收集</a>}
              {access.attendance && <a {...spaLinkProps("/output-attendance?section=attendance", navigate)}>查看出勤提报</a>}
            </div>
          </section>
        </>
      )}
    </section>
  );
}
