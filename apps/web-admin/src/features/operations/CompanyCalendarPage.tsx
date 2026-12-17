import { useCallback } from "react";
import { EntityListPage, PageState } from "@mmos/ui";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { sourceApi } from "./sourceApi";
import { CompanyCalendarEditor } from "./CompanyCalendarEditor";

export function CompanyCalendarPage({ canManage }: { canManage: boolean }) {
  return canManage ? <CalendarWorkspace /> : <PageState state="forbidden" />;
}

function CalendarWorkspace() {
  const state = useResource(useCallback((signal) => sourceApi.options(signal), []), { refreshOnPermissionsChanged: true });
  return (
    <EntityListPage title="公司工作日历" showHeader={false}>
      {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <CompanyCalendarEditor companies={state.data.companies} />}
    </EntityListPage>
  );
}
