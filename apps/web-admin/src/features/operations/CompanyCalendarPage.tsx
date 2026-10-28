import { useCallback } from "react";
import { Typography } from "antd";
import { PageState } from "@mmos/ui";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { sourceApi } from "./sourceApi";
import { CompanyCalendarEditor } from "./CompanyCalendarEditor";
import "./cash.css";

export function CompanyCalendarPage({ canManage }: { canManage: boolean }) {
  return canManage ? <CalendarWorkspace /> : <PageState state="forbidden" />;
}
function CalendarWorkspace() {
  const state = useResource(useCallback(signal => sourceApi.options(signal), []), { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <section className="cash-overview" aria-label="公司工作日历">
    <Typography.Title level={2}>公司工作日历</Typography.Title>
    <Typography.Paragraph type="secondary">统一维护公司工作日、节假日和调休，供项目经营计算使用。修改后相关月份结果进入重算队列。</Typography.Paragraph>
    <CompanyCalendarEditor companies={state.data.companies} />
  </section>;
}
