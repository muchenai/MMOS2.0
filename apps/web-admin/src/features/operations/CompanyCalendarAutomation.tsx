import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Checkbox, Space, Switch, Table, Typography } from "antd";
import { ApiError } from "../projects/api";
import { ResourceState } from "../projects/ResourceState";
import { useMutation, useResource } from "../projects/useResource";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { sourceApi, type CalendarAnnualPreview } from "./sourceApi";
import { formatDateTime } from "../../shared/presentation/dateTime";

const categories: Record<string, string> = { WEEKDAY: "普通工作日", WEEKEND: "周末休息", HOLIDAY: "节假日", MAKEUP: "调休工作日", MANUAL: "人工维护" };
const syncStatusLabels: Record<string, string> = { SUCCEEDED: "刷新完成", FAILED: "刷新失败，保留原日历", RUNNING: "正在刷新", CANCELLED: "已取消（自动刷新授权已变更）" };
const calendarErrorLabels: Record<string, string> = {
  AUTHORIZATION_CHANGED: "自动刷新授权已变更，本次同步已取消",
  INVALID_YEAR: "年份超出支持范围（需在 2004 至 2100 年之间）",
  INVALID_FEED: "第三方节假日数据格式无效或年度安排不完整",
  UNAVAILABLE_YEAR: "该年度节假日安排尚未发布",
  DOWNLOAD_FAILED: "节假日来源下载失败，请稍后重试",
};

export function CompanyCalendarAutomation({ companyId, year, manualRevision = 0, onApplied, onDenied }: {
  companyId: number; year: number; manualRevision?: number; onApplied: () => void; onDenied: (error: Error) => void;
}) {
  const [preview, setPreview] = useState<CalendarAnnualPreview>();
  const [previewManualRevision, setPreviewManualRevision] = useState<number>();
  const [acknowledged, setAcknowledged] = useState(false);
  const [notice, setNotice] = useState<string>();
  const [denied, setDenied] = useState<Error>();
  const previewGeneration = useRef(0);
  const deny = useCallback((error: Error) => {
    previewGeneration.current++;
    setPreview(undefined);
    setDenied(error);
    onDenied(error);
  }, [onDenied]);
  const policy = useResource(useCallback(async (signal: AbortSignal) => {
    try { return await sourceApi.calendarPolicy(companyId, signal); }
    catch (error) {
      if (error instanceof ApiError && [401, 403, 404].includes(error.status)) deny(error);
      throw error;
    }
  }, [companyId, deny]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(deny);
  useEffect(() => {
    const clearPreview = () => { previewGeneration.current++; setPreview(undefined); setAcknowledged(false); };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clearPreview);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clearPreview);
  }, []);
  if (denied) return <Alert type="error" title={denied.message} />;
  const fetchPreview = () => {
    const generation = ++previewGeneration.current;
    void mutation.run(() => sourceApi.previewCalendar({ company_id: companyId, year }), (next) => {
      if (generation !== previewGeneration.current) return;
      setPreview(next);
      setPreviewManualRevision(manualRevision);
      setAcknowledged(false);
      setNotice(undefined);
    });
  };
  return <section aria-label="年度日历自动生成" className="cash-overview">
    <Typography.Title level={5}>{year} 年公司工作日历</Typography.Title>
    <Typography.Paragraph>按周一至周五工作、周末休息生成全年，再应用国家节假日与调休安排。人工日期优先保留。选择上方月份可切换年度；获取来源只产生预览。</Typography.Paragraph>
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
    {notice && <Alert type="success" showIcon title={notice} />}
    <Space wrap>
      <Button aria-label="预览年度日历" disabled={mutation.pending} loading={mutation.pending} onClick={fetchPreview}>预览年度日历</Button>
      {preview && <Button disabled={mutation.pending} onClick={fetchPreview}>重新获取年度来源并预览</Button>}
    </Space>
    {!policy.data ? <ResourceState error={policy.error} reload={policy.reload} /> : <>
      <Space wrap>
        <Switch aria-label="自动刷新公司日历" checked={policy.data.enabled} disabled={mutation.pending || policy.loading} onChange={(enabled) => {
          const version = policy.data?.version;
          if (version === undefined) return;
          void mutation.run(() => sourceApi.saveCalendarPolicy({ company_id: companyId, enabled, version }), () => {
            setNotice(enabled ? "本公司已授权自动刷新" : "本公司已关闭自动刷新");
            policy.reload();
          });
        }} />
        <Typography.Text>本公司自动刷新（默认关闭）</Typography.Text>
      </Space>
      <Typography.Paragraph type="secondary">仅自动更新上海时间下个月起的日期；本月和历史差异保留待人工确认。执行时重新核对授权人的权限。{policy.data.scheduler_enabled ? "服务器已允许自动刷新（仍需调度进程正常运行）。" : "服务器自动刷新开关尚未启用，公司授权不会启动调度。"}</Typography.Paragraph>
      {Object.entries(policy.data.year_status ?? {}).map(([statusYear, status]) => <Alert key={statusYear} type={["FAILED", "CANCELLED"].includes(status.status) ? "warning" : "info"} title={`${statusYear} 年：${syncStatusLabels[status.status] ?? "状态待核对"} · 待确认 ${status.pending_count ?? 0} 天`} description={<details><summary>同步详情</summary><p>最近检查：{formatDateTime(status.checked_at)}</p>{status.error_code && <p>异常原因：{calendarErrorLabels[status.error_code] ?? "同步异常，请稍后重试或联系管理员"}</p>}</details>} />)}
    </>}
    {preview && <>
      {previewManualRevision !== undefined && manualRevision > previewManualRevision && <Alert type="info" showIcon title="手工日历已更新，如需纳入最新手工改动请重新获取预览" />}
      <Alert type="warning" showIcon title="第三方辅助来源：holiday-cn" description="不是官方接口；政府通知链接仅用于溯源，并不证明第三方内容完全准确。请核对预览后应用。" />
      <Space wrap><a href={preview.source_url} target="_blank" rel="noreferrer">数据来源</a>{preview.papers.map((url, index) => <a key={url} href={url} target="_blank" rel="noreferrer">政府通知 {index + 1}</a>)}</Space>
      <details><summary>来源与有效期</summary><Typography.Paragraph style={{ overflowWrap: "anywhere" }}>首次抓取：{formatDateTime(preview.fetched_at)}；本次检查：{formatDateTime(preview.checked_at)}；预览有效至：{formatDateTime(preview.expires_at)}</Typography.Paragraph></details>
      <Typography.Paragraph>将变更 {preview.changed_count} 天，保留 {preview.manual_count} 个人工日期；{preview.protected_count} 天涉及历史日期或本月计算。受影响计算月份：{preview.affected_months.join("、") || "无"}。</Typography.Paragraph>
      {preview.historical_effects && <Checkbox checked={acknowledged} disabled={mutation.pending} onChange={(event) => setAcknowledged(event.target.checked)}>确认影响历史周报并重新计算</Checkbox>}
      <Space wrap style={{ justifySelf: "start" }}>
        <Button type="primary" disabled={mutation.pending || preview.changed_count === 0 || (preview.historical_effects && !acknowledged)} loading={mutation.pending} onClick={() => {
          void mutation.run(() => sourceApi.applyCalendar({ company_id: companyId, token: preview.token, confirm_history: acknowledged }), (saved) => {
            setPreview(undefined);
            setPreviewManualRevision(undefined);
            setAcknowledged(false);
            setNotice(`已应用 ${saved.changed_count} 天，相关月份计算已标记更新`);
            onApplied();
          });
        }}>确认应用年度日历</Button>
      </Space>
      <Table rowKey="day" size="small" scroll={{ x: 640 }} pagination={{ pageSize: 12, showSizeChanger: false }} dataSource={preview.changes} columns={[
        { title: "日期", dataIndex: "day" },
        { title: "原状态", dataIndex: "previous", render: (value: boolean | null) => value === null ? "未登记" : value ? "工作日" : "休息日" },
        { title: "新类别", dataIndex: "category", render: (value: string) => categories[value] ?? value },
        { title: "节假日", dataIndex: "holiday_name" },
        { title: "历史影响", dataIndex: "protected", render: (value: boolean) => value ? "需确认" : "未来日期" },
      ]} />
    </>}
  </section>;
}
