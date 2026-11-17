import type { Schema } from "../projects/api";

export const stateLabels = { ready: "就绪", unavailable: "不可用", unknown: "未知", not_integrated: "未接入" };
export const reasonLabels: Record<string, string> = {
  local_simulation_ready: "合成任务已执行，不消费真实业务任务",
  local_simulation_not_ready: "模拟进程或合成任务尚未就绪",
  local_simulation_observation_failed: "本地模拟信号读取失败",
  heartbeat_missing: "未收到心跳", heartbeat_malformed: "心跳格式异常", heartbeat_future: "心跳时间超前",
  heartbeat_expired: "心跳已过期", heartbeat_not_ready: "心跳未就绪", worker_queue_missing: "未订阅项目队列",
  runtime_metadata_missing: "缺少版本或配置标识", database_unavailable: "数据库不可用", cache_unavailable: "缓存不可用",
  signal_not_integrated: "尚未接入信号", revision_mismatch: "服务版本不一致", config_version_mismatch: "配置版本不一致",
  queue_backlog: "排队积压", stalled_jobs: "任务停滞", task_observation_unavailable: "任务观测不可用",
};
export function reasonLabel(code: string | null) { return code ? reasonLabels[code] ?? "观测未核实" : "—"; }
export function versionVerdict(status: Schema["SystemRuntimeStatus"], browserRevision: string | null) {
  const revisions = [browserRevision, status.backend_revision, ...status.components.filter(item => ["web", "project_worker", "project_beat"].includes(item.key)).map(item => item.state === "ready" ? item.revision : null)];
  const clean = (revision: string | null): revision is string => Boolean(revision && !revision.endsWith("-dirty"));
  const known = revisions.filter(clean);
  if (status.consistency === "mismatch" || new Set(known).size > 1) return "mismatch";
  if (status.consistency === "unknown" || !revisions.every(clean)) return "unknown";
  return "match";
}
export const componentSources: Record<string, string> = {
  web: "后端进程", database: "数据库只读探测", cache: "缓存只读探测", project_worker: "缓存心跳", project_beat: "缓存心跳", hr_tasks: "未接入信号", finance_tasks: "未接入信号",
};
