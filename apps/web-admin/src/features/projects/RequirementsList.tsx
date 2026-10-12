import { useCallback, useState } from "react";
import { Alert, Button, Input, Select, Table } from "antd";
import { EntityListPage, FilterPanel, ProjectNameCell } from "@mmos/ui";
import { FileTextOutlined } from "@ant-design/icons";
import { api, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { enumLabel } from "../../shared/presentation/enumPresentation";
import { CodeValue, DateTimeValue } from "../../shared/presentation/DataValue";
import { RequirementTableLoading } from "./RequirementListLoading";

export function RequirementsList({
  navigate,
  readOnly = false,
  title = "需求列表",
  canCreate = !readOnly,
  canClaim = readOnly,
}: {
  navigate: (path: string) => void;
  readOnly?: boolean;
  title?: string;
  canCreate?: boolean;
  canClaim?: boolean;
}) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState<"ALL" | "DRAFT" | "INCOMPLETE" | "AVAILABLE" | "CLAIMED" | "OFFLINE">(readOnly ? "AVAILABLE" : "ALL");
  const claimMutation = useMutation();
  const loader = useCallback(
    (signal: AbortSignal) =>
      api.requirements(
        { search, offset: (page - 1) * 20, limit: 20, status: status === "ALL" ? undefined : status },
        signal,
      ),
    [search, page, status],
  );
  const state = useResource(loader);
  return (
    <EntityListPage
      variant="commercial"
      title={title}
      actions={
        canCreate && (
          <Button type="primary" onClick={() => navigate("/requirements/new")}>
            创建需求
          </Button>
        )
      }
    >
      <FilterPanel>
        {!readOnly && <Select
          aria-label="需求状态"
          value={status}
          style={{ minWidth: 160 }}
          onChange={(value) => {
            setStatus(value);
            setPage(1);
          }}
          options={[
            { value: "ALL", label: "全部状态" },
            { value: "DRAFT", label: enumLabel("requirement", "DRAFT") },
            { value: "INCOMPLETE", label: enumLabel("requirement", "INCOMPLETE") },
            { value: "AVAILABLE", label: enumLabel("requirement", "AVAILABLE") },
            { value: "CLAIMED", label: enumLabel("requirement", "CLAIMED") },
            { value: "OFFLINE", label: enumLabel("requirement", "OFFLINE") },
          ]}
        />}
        <Input.Search
          aria-label="搜索需求"
          placeholder="搜索需求名称或需求 ID"
          onSearch={(value) => {
            setSearch(value);
            setPage(1);
            state.reload();
          }}
        />

      </FilterPanel>
      {!state.data ? (
        state.loading ? <RequirementTableLoading readOnly={readOnly} /> :
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <Table
          onRow={(row) => clickableRow(() => navigate(`/requirements/${row.id}`))}
          size="small"
          style={{ minHeight: 360 }}
          rowKey="id"
          dataSource={state.data.items}
          scroll={{ x: 1240 }}
          locale={{ emptyText: "暂无需求" }}
          pagination={{
            current: page,
            pageSize: 20,
            total: state.data.count,
            showSizeChanger: false,
            onChange: (value) => {
              setPage(value);
              state.reload();
            },
          }}
          columns={[
            { title: "需求 ID", width: 220, dataIndex: "requirement_code", render: (value: string | null, row) => <CodeValue value={value ?? row.id} /> },
            {
              title: "需求名称",
              width: 280,
              dataIndex: "name",
              render: (value: string, row) => (
                <ProjectNameCell name={value} subtitle={row.business_type || undefined} icon={<FileTextOutlined />}
                  onClick={() => navigate(`/requirements/${row.id}`)}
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
              render: (value: string | null | undefined) => value ? <DateTimeValue value={value} /> : null,
            },
            ...(canClaim
              ? [
                  {
                    title: "操作",
                    key: "actions",
                    render: (_: unknown, row: Schema["RequirementListItem"]) =>
                      row.can_claim ? (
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
                          承接需求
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
    </EntityListPage>
  );
}
import { clickableRow } from "@mmos/ui";
