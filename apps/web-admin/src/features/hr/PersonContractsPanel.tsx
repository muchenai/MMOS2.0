import { useCallback, useState } from "react";
import { Button, Descriptions, Flex, Modal, Table, Typography, type TableColumnsType } from "antd";
import { executionLabels } from "../contracts/contractExecution";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { ResourceState } from "../projects/ResourceState";
import { useResource } from "../projects/useResource";
import { hrApi, onboardingContractPdfPath, type HistoricalContractRow, type LocalOnboardingContractRow } from "./api";

type ContractFields = Pick<LocalOnboardingContractRow, "contract_number" | "execution">;
function summaryColumns<Row extends ContractFields>(): TableColumnsType<Row> {
  return [
    { title: "合同编号", render: (_, row) => row.contract_number || "待核对" },
    { title: "开始日期", render: (_, row) => row.execution?.starts_on ?? "—" },
    { title: "截止日期", render: (_, row) => row.execution?.term_type === "open_ended" ? "无固定期限" : row.execution?.ends_on ?? "—" },
    { title: "执行状态", render: (_, row) => row.execution ? executionLabels[row.execution.state] : "—" },
  ];
}

function OnboardingContracts({ personId }: { personId: number }) {
  const [detail, setDetail] = useState<LocalOnboardingContractRow>();
  const load = useCallback((signal: AbortSignal) => hrApi.localOnboardingContracts(signal, personId), [personId]);
  const state = useResource(load, { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  return <>
    {state.error ? <ResourceState error={state.error} reload={state.reload} /> : <Table<LocalOnboardingContractRow> size="small" loading={state.loading} rowKey="onboarding_id"
      dataSource={state.data ?? []} scroll={{ x: 680 }} pagination={{ pageSize: 10, hideOnSinglePage: true }}
      columns={[...summaryColumns<LocalOnboardingContractRow>(), { title: "详情", render: (_, row) => <Button type="link" onClick={() => setDetail(row)}>查看详情</Button> }, {
        title: "原件", render: (_, row) => row.can_view_original
          ? <Button type="link" href={onboardingContractPdfPath(row.onboarding_id)} target="_blank" rel="noopener noreferrer">查看原件</Button>
          : row.archive_status === "archived" ? "已归档" : "—",
      }]} />}
    <ContractDetailModal row={detail} onClose={() => setDetail(undefined)} />
  </>;
}

const pageSize = 25;

function HistoricalContracts({ personId }: { personId: number }) {
  const [page, setPage] = useState(1);
  const [detail, setDetail] = useState<HistoricalContractRow>();
  const load = useCallback((signal: AbortSignal) =>
    hrApi.historicalContracts("", (page - 1) * pageSize, signal, personId), [page, personId]);
  const state = useResource(load, { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  return <>
    {state.error ? <ResourceState error={state.error} reload={state.reload} /> : <Table<HistoricalContractRow> size="small" loading={state.loading} rowKey="id"
      dataSource={state.data?.items ?? []} scroll={{ x: 760 }}
      pagination={{ current: page, pageSize, total: state.data?.count ?? 0, showSizeChanger: false, hideOnSinglePage: true, onChange: setPage }}
      columns={[{ title: "类型", dataIndex: "contract_type", render: value => value || "待核对" }, ...summaryColumns<HistoricalContractRow>(), { title: "详情", render: (_, row) => <Button type="link" onClick={() => setDetail(row)}>查看详情</Button> }, {
        title: "原件", render: (_, row) => row.can_view_original
          ? <Button type="link" href={`/api/v1/hr/historical-contracts/${row.id}/pdf?download=false`} target="_blank" rel="noopener noreferrer">查看原件</Button>
          : row.has_original ? "已归档" : "—",
      }]} />}
    <ContractDetailModal row={detail} onClose={() => setDetail(undefined)} />
  </>;
}

function ContractDetailModal({ row, onClose }: { row?: HistoricalContractRow | LocalOnboardingContractRow; onClose: () => void }) {
  return <Modal open={!!row} title="合同详情" footer={null} onCancel={onClose}>
    {row && <Descriptions bordered column={1} items={[
      { key: "number", label: "合同编号", children: row.contract_number || "待核对" },
      { key: "type", label: "合同类型", children: row.contract_type || ("onboarding_id" in row ? "入职合同" : "待核对") },
      { key: "starts", label: "开始日期", children: row.execution?.starts_on ?? "—" },
      { key: "ends", label: "结束日期", children: row.execution?.term_type === "open_ended" ? "无固定期限" : row.execution?.ends_on ?? "—" },
      { key: "execution", label: "执行状态", children: row.execution ? executionLabels[row.execution.state] : "待核对" },
      ...(row.execution?.termination_effective_on ? [
        { key: "termination", label: "终止生效日期", children: row.execution.termination_effective_on },
      ] : []),
      { key: "signed", label: "签署时间", children: row.signed_at ? formatDateTime(row.signed_at) : "待核对" },
      ...("revision" in row ? [
        { key: "revision", label: "记录版本", children: row.revision },
        { key: "original", label: "原件状态", children: row.has_original ? "已归档" : "暂无原件" },
      ] : []),
    ]} />}
  </Modal>;
}

export function PersonContractsPanel({ personId, readOnboarding, readHistorical }: {
  personId: number; readOnboarding: boolean; readHistorical: boolean;
}) {
  return <Flex vertical gap={20}>
    {readOnboarding && <section aria-label="入职合同">
      <Typography.Title level={5}>入职合同</Typography.Title>
      <OnboardingContracts personId={personId} />
    </section>}
    {readHistorical && <section aria-label="历史合同">
      <Typography.Title level={5}>历史合同</Typography.Title>
      <HistoricalContracts personId={personId} />
    </section>}
  </Flex>;
}
