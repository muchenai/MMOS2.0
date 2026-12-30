import { RequirementCustomerFilter } from "./RequirementCustomerFilter";
import {
  DEFAULT_REQUIREMENT_FILTERS,
  normalizeRequirementFilters,
  readRequirementFiltersFromParams,
  REQUIREMENT_OWNED_PARAMS,
  requirementDetailUrl,
  requirementListUrl,
  writeRequirementFiltersToParams,
  type RequirementFilterState,
} from "./requirementFilters";
import { useCallback, useState } from "react";
import { Alert, Button, Select, Table, Tooltip } from "antd";
import { CommercialListPage, ProjectNameCell } from "@mmos/ui";
import { FileTextOutlined } from "@ant-design/icons";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { useClampPage, useUrlSyncedPersistedState } from "../../shared/navigation/usePersistedState";
import { api, type RequirementQuery, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { enumLabel } from "../../shared/presentation/enumPresentation";
import { CodeValue, DateTimeValue } from "../../shared/presentation/DataValue";
import { RequirementTableLoading } from "./RequirementListLoading";
import { requirementSections } from "./requirementSections";
import { PmoApplicationPicker } from "./PmoApplicationPicker";

type RequirementsListProps = {
  navigate: (path: string) => void;
  readOnly?: boolean;
  canCreate?: boolean;
  canClaim?: boolean;
  fixedStatus?: RequirementQuery["status"];
  canViewApplications?: boolean;
  canPmoInitiate?: boolean;
};

export function RequirementsList(props: RequirementsListProps) {
  const listPath = requirementSections.find(section => section.status === props.fixedStatus)?.path ?? "/requirements";
  return <RequirementsListContent key={listPath} listPath={listPath} {...props} />;
}

function RequirementsListContent({
  listPath,
  navigate,
  readOnly = false,
  canCreate = !readOnly,
  canClaim = readOnly,
  fixedStatus,
  canViewApplications = true,
  canPmoInitiate = false,
}: RequirementsListProps & { listPath: string }) {
  const [filters, setFilters, resetFilters] = useUrlSyncedPersistedState<RequirementFilterState>({
    slotKey: `requirements.list.${listPath}`,
    defaultValue: DEFAULT_REQUIREMENT_FILTERS,
    ownedParams: REQUIREMENT_OWNED_PARAMS,
    readFromUrl: (params) => readRequirementFiltersFromParams(params),
    writeToUrl: (value, params) => writeRequirementFiltersToParams(listPath, value, params),
    normalize: normalizeRequirementFilters,
  });
  const { search, page, status, customerId } = filters;
  const [pmoRequirement, setPmoRequirement] = useState<Schema["PmoRequirementPage"]["items"][number]>();
  const listUrl = requirementListUrl(listPath, filters);
  const changeFilters = useCallback(
    (patch: Partial<RequirementFilterState>) => {
      setFilters((current) => ({ ...current, ...patch }));
    },
    [setFilters],
  );
  const setPage = useCallback(
    (nextPage: number) => {
      setFilters((current) => ({ ...current, page: nextPage }));
    },
    [setFilters],
  );
  const claimMutation = useMutation();
  const loader = useCallback(
    (signal: AbortSignal) =>
      api.requirements(
        { ...(customerId ? { customer_id: customerId } : {}), search, offset: (page - 1) * 20, limit: 20, status: fixedStatus ?? (status === "ALL" ? undefined : status) },
        signal,
      ),
    [search, page, status, fixedStatus, customerId],
  );
  const state = useResource(loader);
  useClampPage(state.data?.count, page, 20, setPage);
  const hasFilters = Boolean(customerId || search || (!fixedStatus && status !== "ALL"));
  return (
    <CommercialListPage label="需求列表" className="requirement-list"
      toolbar={<>
        <RequirementCustomerFilter value={customerId} onChange={value => changeFilters({ customerId: value, page: 1 })} />
        {!readOnly && !fixedStatus && <Select
          aria-label="需求状态"
          value={status}
          style={{ minWidth: 160 }}
          onChange={(value) => {
            changeFilters({ status: value, page: 1 });
          }}
          options={[
            { value: "ALL", label: "全部状态" },
            { value: "DRAFT", label: enumLabel("requirement", "DRAFT") },
            { value: "INCOMPLETE", label: enumLabel("requirement", "INCOMPLETE") },
            { value: "AVAILABLE", label: enumLabel("requirement", "AVAILABLE") },
            { value: "CLAIMING", label: enumLabel("requirement", "CLAIMING") },
            { value: "CLAIMED", label: enumLabel("requirement", "CLAIMED") },
            { value: "OFFLINE", label: enumLabel("requirement", "OFFLINE") },
          ]}
        />}
        <ControlledSearchInput
          aria-label="搜索需求"
          placeholder="需求名称或需求 ID"
          value={search}
          onSearch={(value) => {
            changeFilters({ search: value, page: 1 });
          }}
        />
        {hasFilters && <Button onClick={resetFilters}>清除条件</Button>}
        {canCreate && <Button className="commercial-toolbar-action" type="primary" onClick={() => navigate("/requirements/new")}>
          创建需求
        </Button>}
      </>}
      tabs={{
        activeKey: requirementSections.find(section => section.status === fixedStatus)?.path ?? "/requirements",
        onChange: path => navigate(requirementListUrl(path, { ...filters, page: 1, status: "ALL" })),
        items: requirementSections.filter(section => (section.status !== "OFFLINE" || !readOnly)
          && (!["CLAIMING", "CLAIMED"].includes(section.status ?? "") || !readOnly || canViewApplications))
          .map(section => ({ key: section.path, label: section.label })),
      }}
    >
      {!state.data ? (
        state.loading ? <RequirementTableLoading readOnly={readOnly} /> :
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <Table
          sticky
          onRow={(row) => clickableRow(() => navigate(requirementDetailUrl(row.id, listUrl)))}
          size="small"
          style={{ minHeight: 360 }}
          rowKey="id"
          dataSource={state.data.items}
          scroll={{ x: 1380 }}
          locale={{ emptyText: customerId || search || fixedStatus || status !== "ALL" ? "暂无匹配需求" : "暂无需求" }}
          pagination={{
            current: page,
            pageSize: 20,
            total: state.data.count,
            showSizeChanger: false,
            onChange: (value) => {
              changeFilters({ page: value });
            },
          }}
          columns={[
            { title: "需求 ID", width: 220, dataIndex: "requirement_code", render: (value: string | null, row) => <CodeValue value={value ?? row.id} /> },
            {
              title: "需求名称",
              width: 280,
              dataIndex: "name",
              render: (value: string, row) => (
                <ProjectNameCell name={value} nameLabel="需求名称" subtitle={row.business_type || undefined} icon={<FileTextOutlined />}
                  onClick={() => navigate(requirementDetailUrl(row.id, listUrl))}
                />
              ),
            },
            {
              title: "客户",
              width: 240,
              ellipsis: { showTitle: false },
              dataIndex: "customer_name",
              render: (value: string | null, row) => {
                const displayName = value?.trim();
                const nameNode = <span className="requirement-customer-name">{displayName || "—"}</span>;
                return (
                  <div className="requirement-customer">
                    {displayName ? <Tooltip title={displayName}>{nameNode}</Tooltip> : nameNode}
                    <small>{row.customer_code || "—"}</small>
                  </div>
                );
              },
            },
            { title: "业务类型", dataIndex: "business_type", render: (value: string) => <EnumTag domain="businessType" value={value} /> },
            { title: "密级标记", dataIndex: "confidentiality_level", render: (value: string) => <EnumTag domain="security" value={value} /> },
            {
              title: "状态",
              dataIndex: "status",
              render: (value: string | undefined) => <EnumTag domain="requirement" value={value ?? "DRAFT"} />,
            },
            {
              title: "需求截止时间",
              dataIndex: "expires_at",
              width: 190,
              render: (value: string | null | undefined) => <DateTimeValue value={value} />,
            },
            ...(canClaim || canPmoInitiate
              ? [
                  {
                    title: "操作",
                    key: "actions",
                    fixed: "right" as const,
                    width: 150,
                    render: (_: unknown, row: Schema["RequirementListItem"]) =>
                      canPmoInitiate && row.status === "AVAILABLE" ? (
                        <Button onClick={() => setPmoRequirement({ id: row.id, version: row.version, label: row.name })}>发起立项申请</Button>
                      ) : row.can_claim && !canPmoInitiate ? (
                        <Button
                          loading={claimMutation.pending}
                          onClick={() =>
                            void claimMutation.run(
                              () =>
                                api.claimRequirement(
                                  row.id,
                                  row.version,
                                  `claim-${row.id}-${Date.now()}`,
                                ),
                              (application) => navigate(`/applications/${application.id}`),
                            )
                          }
                        >
                          发起立项申请
                        </Button>
                      ) : null,
                  },
                ]
              : []),
          ]}
        />
      )}
      {claimMutation.error && (
        <Alert type="error" title={claimMutation.error.message} />
      )}
      {canPmoInitiate && pmoRequirement && <PmoApplicationPicker requirement={pmoRequirement} navigate={navigate} onClose={() => { setPmoRequirement(undefined); state.reload(); }} />}
    </CommercialListPage>
  );
}
import { clickableRow } from "@mmos/ui";
