import { useCallback, useState } from "react";
import { Alert, Select, Space } from "antd";
import { customerCompaniesApi } from "./customerCompaniesApi";
import { useResource } from "./useResource";

export function CompanySelect({ customerId, applicationId, projectId, forApplication = false, value, onChange, id, disabled, initialLabel, placeholder }: {
  customerId?: number; applicationId?: number; projectId?: number; value?: number | null;
  onChange?: (value: number | undefined) => void; id?: string; disabled?: boolean; initialLabel?: string; forApplication?: boolean; placeholder?: string;
}) {
  const [search, setSearch] = useState("");
  const state = useResource(useCallback((signal: AbortSignal) => customerId
    ? customerCompaniesApi.options(customerId, { application_id: applicationId, project_id: projectId, for_application: forApplication && !applicationId && !projectId, search, limit: 100 }, signal)
    : Promise.resolve({ count: 0, items: [] }), [customerId, applicationId, projectId, forApplication, search]), { refreshOnPermissionsChanged: true });
  const options = (state.data?.items ?? []).map(company => ({ value: company.company_id, label: `${company.short_name} · ${company.full_name}${company.status === "INACTIVE" ? "（已停用）" : ""}` }));
  if (value && !options.some(option => option.value === value)) options.push({ value, label: initialLabel || `主体 #${value}` });
  return <Space orientation="vertical" style={{ width: "100%" }}>
    <Select<number> id={id} style={{ width: "100%" }} value={value ?? undefined} onChange={onChange} disabled={disabled || !customerId} allowClear showSearch={{ filterOption: false, onSearch: setSearch }} options={options} loading={!state.data && !state.error} placeholder={customerId ? (placeholder ?? "搜索并选择公司主体（选填）") : "请先选择客户"} getPopupContainer={trigger => trigger.parentElement ?? document.body} />
    {state.error && <Alert type="error" title={state.error.message} />}
  </Space>;
}
