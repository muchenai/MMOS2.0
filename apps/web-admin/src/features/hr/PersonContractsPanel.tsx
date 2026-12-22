import { useCallback, useState } from "react";
import { Button, Descriptions, Flex, Modal, Table, Tag, Typography, type TableColumnsType } from "antd";
import {
  certificatesApi,
  type CertificateRecordItem,
  type SchoolDocumentItem,
} from "../contracts/certificatesApi";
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

const CERT_STATUS_META: Record<string, { label: string; color: string }> = {
  NEEDS_REVIEW: { label: "人工复核", color: "warning" },
  SKIPPED: { label: "已跳过", color: "default" },
  QUEUED: { label: "排队推送中", color: "processing" },
  SENDING: { label: "推送中", color: "processing" },
  SENT: { label: "已送达本人", color: "success" },
  FAILED: { label: "发送失败", color: "error" },
  RESULT_PENDING: { label: "结果待查", color: "orange" },
};

const SCHOOL_SEAL_STATUS_META: Record<string, { label: string; color: string }> = {
  NOT_REQUESTED: { label: "未申请用章", color: "default" },
  PENDING_APPROVAL: { label: "待审批/评估", color: "processing" },
  APPROVED: { label: "已批准待用章", color: "blue" },
  SEALED: { label: "已用章归档", color: "success" },
  REJECTED: { label: "已驳回", color: "error" },
};

function PersonCertificates({ personId }: { personId: number }) {
  const load = useCallback(
    (signal: AbortSignal) => certificatesApi.listRecords({ person_id: personId, offset: 0, limit: 50 }, signal),
    [personId],
  );
  const state = useResource(load, { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  return state.error ? (
    <ResourceState error={state.error} reload={state.reload} />
  ) : (
    <Table<CertificateRecordItem>
      size="small"
      loading={state.loading}
      rowKey="id"
      dataSource={state.data?.items ?? []}
      scroll={{ x: 680 }}
      pagination={{ pageSize: 10, hideOnSinglePage: true }}
      locale={{ emptyText: "暂无证明记录" }}
      columns={[
        { title: "证明类型", dataIndex: "certificate_type", width: 120 },
        { title: "归属主体", dataIndex: "company_name", width: 180 },
        { title: "申请单号", dataIndex: "application_no", width: 130, render: v => v || "—" },
        { title: "开具日期", dataIndex: "issue_date", width: 110, render: v => v || "—" },
        {
          title: "推送状态",
          width: 115,
          render: (_, r) => {
            const meta = CERT_STATUS_META[r.status] ?? { label: r.status, color: "default" };
            return <Tag color={meta.color}>{meta.label}</Tag>;
          },
        },
        {
          title: "成品",
          width: 100,
          render: (_, r) =>
            r.has_pdf ? (
              <Button
                type="link"
                href={certificatesApi.recordPdfPath(r.id)}
                target="_blank"
                rel="noopener noreferrer"
              >
                下载 PDF
              </Button>
            ) : (
              "—"
            ),
        },
      ]}
    />
  );
}

function PersonSchoolDocuments({ personId }: { personId: number }) {
  const load = useCallback(
    (signal: AbortSignal) =>
      certificatesApi.listSchoolDocuments({ person_id: personId, offset: 0, limit: 50 }, signal),
    [personId],
  );
  const state = useResource(load, { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  return state.error ? (
    <ResourceState error={state.error} reload={state.reload} />
  ) : (
    <Table<SchoolDocumentItem>
      size="small"
      loading={state.loading}
      rowKey="id"
      dataSource={state.data?.items ?? []}
      scroll={{ x: 680 }}
      pagination={{ pageSize: 10, hideOnSinglePage: true }}
      locale={{ emptyText: "暂无学校原件" }}
      columns={[
        { title: "原件分类", dataIndex: "doc_type_label", width: 140 },
        { title: "追溯主体", dataIndex: "company_name", width: 180, render: v => v || "待核对" },
        { title: "原文件名", dataIndex: "original_file_name", width: 170 },
        {
          title: "盖章状态",
          width: 125,
          render: (_, r) => {
            const meta = SCHOOL_SEAL_STATUS_META[r.seal_status] ?? {
              label: r.seal_status,
              color: "default",
            };
            return <Tag color={meta.color}>{meta.label}</Tag>;
          },
        },
        {
          title: "文件",
          width: 150,
          render: (_, r) => (
            <div style={{ display: "inline-flex", gap: 4 }}>
              <Button
                type="link"
                href={certificatesApi.schoolDocumentFilePath(r.id, "original")}
                target="_blank"
                rel="noopener noreferrer"
              >
                原件
              </Button>
              {r.has_final_file && (
                <Button
                  type="link"
                  href={certificatesApi.schoolDocumentFilePath(r.id, "final")}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  盖章成品
                </Button>
              )}
            </div>
          ),
        },
      ]}
    />
  );
}

export function PersonContractsPanel({
  personId,
  readOnboarding,
  readHistorical,
  readCertificates = false,
  readSchoolDocuments = false,
}: {
  personId: number;
  readOnboarding: boolean;
  readHistorical: boolean;
  readCertificates?: boolean;
  readSchoolDocuments?: boolean;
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
    {readCertificates && <section aria-label="证明记录">
      <Typography.Title level={5}>证明办理记录（只读）</Typography.Title>
      <PersonCertificates personId={personId} />
    </section>}
    {readSchoolDocuments && <section aria-label="学校原件">
      <Typography.Title level={5}>学校原件归档（只读）</Typography.Title>
      <PersonSchoolDocuments personId={personId} />
    </section>}
  </Flex>;
}
