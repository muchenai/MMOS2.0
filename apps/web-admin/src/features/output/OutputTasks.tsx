import { useCallback, useEffect, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Modal,
  Space,
  Table,
  Tag,
  Typography,
} from "antd";
import { useOutputPolling } from "./useOutputPolling";
import { outputApi } from "./api";
import { outputValue } from "./presentation";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { jobStatuses, outputError } from "./presentation";
export function OutputTasks({
  projectId,
  navigate,
}: {
  projectId: number;
  navigate: (path: string) => void;
}) {
  const [page, setPage] = useState(1);
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        outputApi.jobs(
          projectId,
          { offset: (page - 1) * 20, limit: 20 },
          signal,
        ),
      [projectId, page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const running = state.data?.items.some((job) =>
    ["QUEUED", "RUNNING"].includes(job.status),
  );
  useOutputPolling(Boolean(running), state.data, state.reload);
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  return (
    <Table
      size="small"
      rowKey="id"
      scroll={{ x: 1200 }}
      dataSource={state.data.items}
      pagination={{
        current: page,
        total: state.data.count,
        pageSize: 20,
        showSizeChanger: false,
        onChange: setPage,
      }}
      columns={[
        {
          title: "状态",
          dataIndex: "status",
          render: (value) => (
            <Tag
              color={
                value === "FAILED"
                  ? "error"
                  : value === "PARTIAL"
                    ? "warning"
                    : value === "SUCCEEDED"
                      ? "success"
                      : "processing"
              }
            >
              {jobStatuses[value]}
            </Tag>
          ),
        },
        {
          title: "日期范围",
          render: (_, job) => `${job.date_from} 至 ${job.date_to}`,
        },
        { title: "操作人", dataIndex: "actor_name", render: outputValue },
        { title: "来源版本", dataIndex: "source_version" },
        {
          title: "处理 / 更新 / 异常 / 删除",
          render: (_, job) =>
            `${job.processed_count} / ${job.updated_count} / ${job.error_count} / ${job.deleted_count}`,
        },
        { title: "执行次数", dataIndex: "attempt" },
        {
          title: "删除校验",
          dataIndex: "deletion_status",
          render: (value) =>
            value === "VERIFIED" ? "已核实" : "待核实，保留记录",
        },
        { title: "失败说明", dataIndex: "error_code", render: outputError },
        {
          title: "申请时间",
          dataIndex: "requested_at",
          render: formatDateTime,
        },
        {
          title: "操作",
          render: (_, job) => (
            <Button onClick={() => navigate(`/outputs/jobs/${job.id}`)}>
              任务详情
            </Button>
          ),
        },
      ]}
    />
  );
}
export function OutputJobDetail({
  jobId,
  navigate,
}: {
  jobId: number;
  navigate: (path: string) => void;
}) {
  const [page, setPage] = useState(1);
  const [fields, setFields] = useState<Record<string, unknown>>();
  const state = useResource(
    useCallback(
      (signal: AbortSignal) => outputApi.job(jobId, (page - 1) * 20, signal),
      [jobId, page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  useEffect(() => {
    const clear = () => setFields(undefined);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  const status = state.data?.job.status;
  useOutputPolling(
    Boolean(status && ["QUEUED", "RUNNING"].includes(status)),
    state.data,
    state.reload,
  );
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  const { job, errors, error_count } = state.data;
  return (
    <Card
      title={`${job.project_name} · 同步任务 #${job.id}`}
      extra={
        <Space wrap>
          <Button onClick={state.reload}>刷新状态</Button>
          <Button
            onClick={() => navigate(`/outputs/projects/${job.project_id}`)}
          >
            返回项目产出
          </Button>
        </Space>
      }
    >
      <Descriptions
        bordered
        size="small"
        column={2}
        items={[
          {
            key: "status",
            label: "状态",
            children: <Tag>{jobStatuses[job.status]}</Tag>,
          },
          { key: "actor", label: "操作人", children: job.actor_name },
          {
            key: "dates",
            label: "日期范围",
            children: `${job.date_from} 至 ${job.date_to}`,
          },
          { key: "source", label: "来源版本", children: job.source_version },
          {
            key: "counts",
            label: "处理 / 更新 / 异常 / 删除",
            children: `${job.processed_count} / ${job.updated_count} / ${job.error_count} / ${job.deleted_count}`,
          },
          { key: "attempt", label: "执行次数", children: job.attempt },
          {
            key: "delete",
            label: "删除校验",
            children:
              job.deletion_status === "VERIFIED"
                ? "已核实，确认删除的历史事实已移除"
                : "待核实，原记录保留",
          },
          {
            key: "error",
            label: "失败说明",
            children: outputError(job.error_code),
          },
          {
            key: "requested",
            label: "申请时间",
            children: formatDateTime(job.requested_at),
          },
          {
            key: "finished",
            label: "完成时间",
            children: formatDateTime(job.finished_at),
          },
        ]}
      />
      {job.status === "FAILED" && (
        <Alert
          type="error"
          title="请检查来源授权与字段后，在项目产出页重新发起同步。"
        />
      )}
      {state.data.schema_attempts?.map(attempt => (
        <Alert key={attempt.attempt} style={{ marginTop: 12 }} showIcon
          type={attempt.status === "FAILED" ? "error" : attempt.status === "VALIDATED" ? "success" : "info"}
          title={`第 ${attempt.attempt} 次字段校验${attempt.status === "FAILED" ? "失败，历史产出保留" : attempt.status === "VALIDATED" ? "通过" : "读取中"}`}
          description={<>
            {attempt.read_mode === "CALCULATED" && <p>读取方式：当前子表计算结果 · 版本 {attempt.source_revision || "未知"} · 不自动删除缺失记录</p>}
            <p>实际表头：{attempt.actual_columns?.join("、") || "尚未读取到有效表头"}</p>
            <p>保存的映射：{Object.entries(attempt.field_mapping).map(([target, source]) => `${target} ← ${source}`).join("；") || "使用标准原名列"}</p>
            {Boolean(attempt.missing_columns?.length) && <p>本次缺失列：{attempt.missing_columns?.join("、")}</p>}
          </>} />
      ))}
      <Typography.Title level={5}>异常记录</Typography.Title>
      <Table
        rowKey="id"
        size="small"
        scroll={{ x: 600 }}
        dataSource={errors}
        pagination={{
          current: page,
          total: error_count,
          pageSize: 20,
          showSizeChanger: false,
          onChange: setPage,
        }}
        columns={[
          { title: "行号", dataIndex: "row_index" },
          {
            title: "来源记录",
            dataIndex: "source_record_key",
            render: outputValue,
          },
          { title: "原因", dataIndex: "code", render: outputError },
          {
            title: "操作",
            render: (_, row) => (
              <Button onClick={() => setFields(row.raw_fields)}>
                来源字段
              </Button>
            ),
          },
        ]}
      />
      <Modal
        title="异常来源字段"
        open={Boolean(fields)}
        destroyOnHidden
        onCancel={() => setFields(undefined)}
        footer={null}
        style={{ maxWidth: "calc(100vw - 32px)" }}
      >
        <Descriptions
          column={1}
          items={Object.entries(fields || {}).map(([key, value]) => ({
            key,
            label: key,
            children: (
              <span style={{ overflowWrap: "anywhere" }}>
                {outputValue(value)}
              </span>
            ),
          }))}
        />
      </Modal>
    </Card>
  );
}
