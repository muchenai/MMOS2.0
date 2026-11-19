import { RequirementCustomerFilter } from "./RequirementCustomerFilter";
import { readRequirementFilters, requirementListUrl, requirementDetailUrl } from "./requirementFilters";
import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Input, Select, Table } from "antd";
import { CommercialWorkbench, ProjectNameCell } from "@mmos/ui";
import { FileTextOutlined } from "@ant-design/icons";
import { api, type RequirementQuery, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { enumLabel } from "../../shared/presentation/enumPresentation";
import { CodeValue, DateTimeValue } from "../../shared/presentation/DataValue";
import { RequirementTableLoading } from "./RequirementListLoading";
import { requirementSections } from "./requirementSections";
import { PmoApplicationPicker } from "./PmoApplicationPicker";

export function RequirementsList({
  navigate,
  readOnly = false,
  title = "需求列表",
  canCreate = !readOnly,
  canClaim = readOnly,
  fixedStatus,
  canViewApplications = true,
  canPmoInitiate = false,
}: {
  navigate: (path: string) => void;
  readOnly?: boolean;
  title?: string;
  canCreate?: boolean;
  canClaim?: boolean;
  fixedStatus?: RequirementQuery["status"];
  canViewApplications?: boolean;
  canPmoInitiate?: boolean;
}) {
  const [filters, setFilters] = useState(readRequirementFilters);
  const { search, page, status, customerId } = filters;
  const [searchInput, setSearchInput] = useState(search);
  const [pmoRequirement, setPmoRequirement] = useState<Schema["PmoRequirementPage"]["items"][number]>();
  const listPath = requirementSections.find(section => section.status === fixedStatus)?.path ?? "/requirements";
  const listUrl = requirementListUrl(listPath, filters);
  const changeFilters = (patch: Partial<typeof filters>) => {
    const next = { ...filters, ...patch };
    setFilters(next);
    window.history.replaceState(window.history.state, "", requirementListUrl(listPath, next));
    state.reload();
  };
  useEffect(() => {
    const restore = () => { const next = readRequirementFilters(); setFilters(next); setSearchInput(next.search); };
    window.addEventListener("popstate", restore);
    return () => window.removeEventListener("popstate", restore);
  }, []);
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
  return (
    <CommercialWorkbench
      pinStatusTabs
      title={title}
      description="查看可申请需求、承接申请进度与下架记录。"
      stats={[]}
      actions={
        canCreate && (
          <Button type="primary" onClick={() => navigate("/requirements/new")}>
            创建需求
          </Button>
        )
      }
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
        <Input.Search
          aria-label="搜索需求"
          placeholder="需求名称或需求 ID"
          value={searchInput}
          onChange={event => setSearchInput(event.target.value)}
          onSearch={(value) => {
            changeFilters({ search: value.trim(), page: 1 });
          }}
        />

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
          scroll={{ x: 1240 }}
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
            { title: "客户", width: 180, dataIndex: "customer_name", render: (value: string | null, row) => (
              <div className="requirement-customer">
                <span>{value || "—"}</span>
                <small>{row.customer_code || "—"}</small>
              </div>
            ) },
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
    </CommercialWorkbench>
  );
}
import { clickableRow } from "@mmos/ui";
