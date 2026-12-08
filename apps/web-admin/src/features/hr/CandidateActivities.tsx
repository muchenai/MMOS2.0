import { useCallback, useRef, useState } from "react";
import { QrcodeOutlined } from "@ant-design/icons";
import {
  Alert,
  Button,
  DatePicker,
  Form,
  Input,
  Modal,
  QRCode,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from "antd";
import dayjs from "dayjs";
import type { components } from "@mmos/api-client";
import { projectTrainingApi } from "./projectTrainingApi";
import { useMutation, useResource } from "../projects/useResource";
import { formatSourceTime } from "./candidateSourceLabels";
import { hrApi } from "./api";
import { copyNameText } from "@mmos/ui";
import { CandidateProfileValue } from "./CandidateProfileGroups";
import { useClampPage } from "../../shared/navigation/usePersistedState";

export function TrainingCheckoutCode() {
  const code = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState("");
  const link = new URL("/training-checkout", window.location.origin).href;
  return (
    <>
      <Button
        icon={<QrcodeOutlined />}
        onClick={() => {
          setStatus("");
          setOpen(true);
        }}
      >
        培训签退二维码
      </Button>
      {open && (
        <Modal
          open
          centered
          width={440}
          title="新人培训签退二维码"
          footer={null}
          onCancel={() => setOpen(false)}
        >
          <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
            <Typography.Text type="secondary">
              新人首日基础培训结束后，扫码或打开链接填写姓名和手机号提交签退。
            </Typography.Text>
            <Space wrap align="center" size="large">
              <div ref={code}>
                <QRCode value={link} size={172} />
              </div>
              <Space orientation="vertical">
                <Button
                  type="primary"
                  onClick={() => {
                    const canvas = code.current?.querySelector("canvas");
                    if (!canvas) return;
                    const anchor = document.createElement("a");
                    anchor.download = "新人培训签退二维码.png";
                    anchor.href = canvas.toDataURL("image/png");
                    anchor.click();
                  }}
                >
                  下载二维码
                </Button>
                <Button
                  onClick={() => {
                    void copyNameText(link).then((copied) =>
                      setStatus(copied ? "签退链接已复制" : "复制失败，请使用下方链接"),
                    );
                  }}
                >
                  复制签退链接
                </Button>
                <Typography.Link href={link} target="_blank" rel="noreferrer">
                  打开签退表单
                </Typography.Link>
                {status && <Typography.Text role="status">{status}</Typography.Text>}
              </Space>
            </Space>
          </Space>
        </Modal>
      )}
    </>
  );
}

export function CandidateArrivals({
  unsigned,
  day: controlledDay,
  onDayChange,
  navigate,
}: {
  unsigned: boolean;
  day?: string;
  onDayChange?: (day: string) => void;
  navigate?: (path: string) => void;
}) {
  const [localDay, setLocalDay] = useState(() => dayjs().format("YYYY-MM-DD"));
  const day = controlledDay ?? localDay;
  const setDay = onDayChange ?? setLocalDay;
  const state = useResource(
    useCallback(
      (signal: AbortSignal) => projectTrainingApi.arrivals(day, unsigned, signal),
      [day, unsigned],
    ),
    { refreshOnPermissionsChanged: true },
  );
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Space wrap>
        <DatePicker
          aria-label="人员到岗日期"
          value={dayjs(day)}
          allowClear={false}
          onChange={(value) => value && setDay(value.format("YYYY-MM-DD"))}
        />
        <Button onClick={state.reload}>刷新名单</Button>
        <Typography.Text>{state.data?.total ?? 0} 人</Typography.Text>
      </Space>
      {state.error && <Alert type="error" title={state.error.message} />}
      <Table
        rowKey="id"
        sticky
        loading={state.loading}
        dataSource={state.data?.items ?? []}
        scroll={{ x: 960 }}
        columns={[
          {
            title: "姓名",
            dataIndex: "name",
            width: 144,
            render: (value, row) =>
              navigate ? (
                <Button
                  type="link"
                  style={{
                    paddingInline: 0,
                    height: "auto",
                    maxWidth: "100%",
                    whiteSpace: "normal",
                    textAlign: "left",
                  }}
                  onClick={() => navigate(`/hr/candidates/${row.id}`)}
                >
                  {value || "姓名待核对"}
                </Button>
              ) : (
                value || "姓名待核对"
              ),
          },
          { title: "需求项目", dataIndex: "project", width: 200 },
          {
            title: "项目负责人",
            dataIndex: "project_owner",
            width: 140,
            render: (value) => {
              if (Array.isArray(value)) {
                const names = value
                  .map((item) => (typeof item === "object" && item ? item.name : item))
                  .filter(Boolean);
                return names.length ? names.join("、") : "—";
              }
              if (value && typeof value === "object" && "name" in value) {
                return String((value as { name?: unknown }).name || "—");
              }
              return value ? String(value) : "—";
            },
          },
          { title: "招聘联络人", dataIndex: "recruiter", width: 120 },
          { title: "应聘岗位", dataIndex: "role", width: 180 },
          {
            title: "第一天状态",
            dataIndex: "first_day_status",
            width: 130,
            render: (value) => value || "待确定",
          },
        ]}
      />
    </Space>
  );
}

type Checkout = components["schemas"]["TrainingCheckoutRow"];
function CandidateChoice({
  name,
  value,
  onChange,
}: {
  name: string;
  value?: number;
  onChange?: (value: number) => void;
}) {
  const [search, setSearch] = useState(name);
  const options = useResource(
    useCallback(
      (signal: AbortSignal) => hrApi.candidatePage({ q: search, page: 1, page_size: 30 }, signal),
      [search],
    ),
    { refreshOnPermissionsChanged: true },
  );
  return (
    <Select
      showSearch
      filterOption={false}
      value={value}
      onChange={onChange}
      onSearch={setSearch}
      loading={options.loading}
      options={options.data?.items.map((row) => ({
        value: row.id,
        label: `${row.name || "姓名待核对"} · ${row.training_project_name || row.project || "项目待核对"} · ${row.arrival_date || "日期待核对"}`,
      }))}
    />
  );
}
export function CandidateCheckouts({
  page: controlledPage,
  onPageChange,
  navigate,
}: {
  page?: number;
  onPageChange?: (page: number) => void;
  navigate?: (path: string) => void;
}) {
  const [localPage, setLocalPage] = useState(1);
  const page = controlledPage ?? localPage;
  const setPage = onPageChange ?? setLocalPage;
  const [resolving, setResolving] = useState<Checkout>();
  const state = useResource(
    useCallback((signal: AbortSignal) => projectTrainingApi.checkouts(page, signal), [page]),
    { refreshOnPermissionsChanged: true },
  );
  useClampPage(state.data?.total, page, 20, setPage);
  const mutation = useMutation(state.deny);
  return (
    <>
      <Button onClick={state.reload}>刷新签退记录</Button>
      {state.error && <Alert type="error" title={state.error.message} />}
      {mutation.error && !resolving && <Alert type="error" title={mutation.error.message} />}
      <Table
        rowKey="id"
        sticky
        loading={state.loading}
        dataSource={state.data?.items ?? []}
        scroll={{ x: 1580 }}
        pagination={{
          current: page,
          total: state.data?.total ?? 0,
          pageSize: 20,
          onChange: setPage,
        }}
        columns={[
          {
            title: "姓名",
            dataIndex: "name",
            width: 140,
            render: (value, row) =>
              row.candidate_id && navigate ? (
                <Button
                  type="link"
                  style={{
                    paddingInline: 0,
                    height: "auto",
                    maxWidth: "100%",
                    whiteSpace: "normal",
                    textAlign: "left",
                  }}
                  onClick={() => navigate(`/hr/candidates/${row.candidate_id}`)}
                >
                  {value}
                </Button>
              ) : (
                value
              ),
          },
          { title: "电话号码", dataIndex: "phone", width: 130 },
          { title: "提交时间", dataIndex: "submitted_at", width: 150, render: formatSourceTime },
          {
            title: "培训意向",
            dataIndex: "intention",
            width: 120,
            render: (value) => (value === "participate" ? "参与项目培训" : "放弃培训"),
          },
          { title: "实际培训地点", dataIndex: "training_location", width: 130 },
          { title: "工作地点", dataIndex: "work_location", width: 120 },
          { title: "需求项目", dataIndex: "project", width: 180 },
          {
            title: "培训群链接",
            dataIndex: "group_link",
            width: 180,
            render: (value) => (
              <span style={{ overflowWrap: "anywhere", wordBreak: "break-word" }}>
                <CandidateProfileValue value={value} />
              </span>
            ),
          },
          { title: "放弃原因", dataIndex: "decline_reason", width: 140 },
          {
            title: "关联结果",
            key: "match",
            width: 130,
            render: (_, row) =>
              row.match_state === "matched" ? (
                <Tag color="green">已关联</Tag>
              ) : (
                <Space size={4}>
                  <Tag color="orange">待核对</Tag>
                  {state.data?.can_resolve && (
                    <Button type="link" style={{ paddingInline: 4 }} onClick={() => setResolving(row)}>
                      核对
                    </Button>
                  )}
                </Space>
              ),
          },
          {
            title: "飞书同步状态",
            key: "writeback",
            width: 160,
            render: (_, row) => (
              <Space size={4}>
                {(
                  {
                    pending: "待同步",
                    running: "同步中",
                    blocked: "配置待核对",
                    failed: "同步失败",
                    succeeded: "已同步飞书",
                    superseded: "已由后续结论替代",
                  } as Record<string, string>
                )[row.writeback_state ?? ""] ?? "等待关联"}
                {row.can_retry_writeback && row.candidate_id && (
                  <Button
                    type="link"
                    style={{ paddingInline: 4 }}
                    loading={mutation.pending}
                    onClick={() =>
                      void mutation.run(
                        () => projectTrainingApi.retryWriteback(row.candidate_id!),
                        state.reload,
                      )
                    }
                  >
                    重新同步
                  </Button>
                )}
              </Space>
            ),
          },
        ]}
      />
      {resolving && (
        <Modal
          open
          title={`核对签退 · ${resolving.name}`}
          footer={null}
          onCancel={() => !mutation.pending && setResolving(undefined)}
        >
          <Typography.Paragraph>
            请核实本人、到岗日期与实际参训项目，选择正确的候选人记录。
          </Typography.Paragraph>
          <Form<{ candidate_id: number; reason: string }>
            layout="vertical"
            onFinish={(values) =>
              void mutation.run(
                () =>
                  projectTrainingApi.resolve(resolving.id, {
                    ...values,
                    expected_version: resolving.version,
                  }),
                () => {
                  setResolving(undefined);
                  state.reload();
                },
              )
            }
          >
            <Form.Item name="candidate_id" label="候选人" rules={[{ required: true }]}>
              <CandidateChoice name={resolving.name} />
            </Form.Item>
            <Form.Item
              name="reason"
              label="核对依据"
              rules={[{ required: true, whitespace: true }]}
            >
              <Input.TextArea maxLength={2000} />
            </Form.Item>
            {mutation.error && <Alert type="error" title={mutation.error.message} />}
            <Button type="primary" htmlType="submit" loading={mutation.pending}>
              确认关联
            </Button>
          </Form>
        </Modal>
      )}
    </>
  );
}
