import { useState } from "react";
import { Alert, Button, Descriptions, Modal, Popconfirm, Radio, Segmented, Space, Table, Tabs, Typography } from "antd";
import type { Schema } from "../projects/api";
import { useMutation } from "../projects/useResource";
import { hrApi } from "./api";

const countLabels: Record<string, string> = {
  EMPLOYED: "核验为在职",
  LEFT: "核验为离职",
  RESIGNED: "核验为离职",
  UNCHANGED: "保持不变",
  REVIEW: "待人工核对",
  UNMAPPED: "未映射账号",
};

const syncIssueReasonLabels: Record<string, string> = {
  account_not_visible: "飞书通讯录未查询到该账号（可能不可见或权限范围不足）",
  no_unique_employee_match: "飞书通讯录中未找到唯一匹配工号的账号",
  mapping_identity_conflict: "已有账号映射与人员主库工号或公司不一致",
  employee_no_conflict: "飞书账号工号与人员主库工号不一致",
  local_lifecycle_conflict: "人员主库已离职或已停用，需人工核实后处理",
  pending_onboarding: "人员处于待入职状态，需核实签署结果后再转在职",
  account_not_usable: "飞书账号未激活、已冻结或未加入企业",
};

function makeBatchKey() {
  const random = Math.random().toString(36).slice(2, 10);
  return `ui-emp-${Date.now().toString(36)}-${random}`;
}

function EmploymentSyncTab({
  onChanged,
  onDeny,
}: {
  onChanged: () => void;
  onDeny?: (error: Error) => void;
}) {
  const [profile, setProfile] = useState<"directory" | "hr">("directory");
  const [batchKey, setBatchKey] = useState<string>(() => makeBatchKey());
  const [preview, setPreview] = useState<Schema["FeishuEmploymentSyncOut"]>();
  const [applied, setApplied] = useState<Schema["FeishuEmploymentSyncOut"]>();
  const previewMutation = useMutation(onDeny);
  const applyMutation = useMutation(onDeny);

  const runPreview = () => {
    const nextBatch = makeBatchKey();
    setBatchKey(nextBatch);
    setApplied(undefined);
    void previewMutation.run(
      () =>
        hrApi.syncPeopleFeishuEmployment({
          batch_key: nextBatch,
          app_profile: profile,
          expected_digest: null,
        }),
      (result) => {
        setPreview(result);
      },
    );
  };

  const runApply = () => {
    if (!preview) return;
    void applyMutation.run(
      () =>
        hrApi.syncPeopleFeishuEmployment({
          batch_key: batchKey,
          app_profile: profile,
          expected_digest: preview.digest,
        }),
      (result) => {
        setApplied(result);
        setPreview(result);
        onChanged();
      },
    );
  };

  const countsEntries = Object.entries(preview?.counts ?? {});
  const error = applyMutation.error || previewMutation.error;

  return (
    <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
      <Typography.Paragraph type="secondary" style={{ marginBottom: 0 }}>
        按飞书通讯录账号状态比对人员主库任职/离职标记，不创建新人员、账号或身份映射。需先预览差异并核对摘要，再确认应用（仅超级管理员可执行）。
      </Typography.Paragraph>
      <Space wrap align="center">
        <span>通讯录应用来源：</span>
        <Radio.Group
          value={profile}
          onChange={(event) => {
            setProfile(event.target.value);
            setPreview(undefined);
            setApplied(undefined);
          }}
          options={[
            { value: "directory", label: "通讯录应用" },
            { value: "hr", label: "独立人事应用" },
          ]}
        />
      </Space>
      <Space wrap>
        <Button loading={previewMutation.pending} onClick={runPreview}>
          预览变更差异
        </Button>
        <Popconfirm
          title="确认应用本次飞书任职状态变更？"
          description={
            preview
              ? `将按预览结果更新在职/离职状态（在职 ${preview.counts.EMPLOYED ?? 0} 人，离职 ${(preview.counts.LEFT ?? 0) + (preview.counts.RESIGNED ?? 0)} 人），离职人员将同步收回登录权限。`
              : "将按最新预览结果批量更新人员在职状态。"
          }
          okText="确认应用"
          cancelText="取消"
          disabled={!preview || Boolean(applied)}
          onConfirm={runApply}
        >
          <Button
            type="primary"
            disabled={!preview || Boolean(applied)}
            loading={applyMutation.pending}
          >
            确认应用变更
          </Button>
        </Popconfirm>
      </Space>
      {error && <Alert type="error" showIcon title={error.message} />}
      {applied && (
        <Alert
          type="success"
          showIcon
          title={`飞书任职状态同步已应用：本次更新 ${applied.updated} 人`}
        />
      )}
      {preview && (
        <>
          <Descriptions
            bordered
            size="small"
            column={2}
            items={[
              {
                key: "app",
                label: "同步来源",
                children: profile === "directory" ? "飞书通讯录应用" : "飞书独立人事应用",
              },
              { key: "updated", label: "已更新人数", children: preview.updated },
              ...countsEntries.map(([key, value]) => ({
                key,
                label: countLabels[key] ?? key,
                children: value,
              })),
            ]}
          />
          {preview.issues.length > 0 && (
            <Table
              rowKey={(row) => `${row.person_id}-${row.reason}`}
              size="small"
              scroll={{ x: 560 }}
              pagination={{ pageSize: 5 }}
              dataSource={preview.issues}
              columns={[
                { title: "姓名", dataIndex: "person_name", width: 110, render: (v: string | undefined) => v || "—" },
                { title: "员工编号", dataIndex: "employee_no", width: 130, render: (v: string | undefined) => v || "—" },
                {
                  title: "待核对原因",
                  dataIndex: "reason",
                  render: (v: string) => syncIssueReasonLabels[v] ?? "待人工核对飞书账号与主库信息",
                },
              ]}
            />
          )}
        </>
      )}
    </Space>
  );
}

function WorkExperienceTab({ onDeny }: { onDeny?: (error: Error) => void }) {
  const [kind, setKind] = useState<"person" | "candidate">("person");
  const [result, setResult] = useState<Schema["WorkExperienceBackfillOut"]>();
  const mutation = useMutation(onDeny);

  const runBatch = (afterId: number) => {
    void mutation.run(
      () =>
        hrApi.backfillWorkExperience({
          kind,
          after_id: afterId,
          page_size: 200,
          max_pages: 5,
        }),
      (summary) => setResult(summary),
    );
  };

  return (
    <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
      <Typography.Paragraph type="secondary" style={{ marginBottom: 0 }}>
        分页扫描尚未生成工作经历摘要的存量记录并投递后台提取任务；重复触发会自动跳过已完成记录，可安全续跑。
      </Typography.Paragraph>
      <Segmented
        aria-label="工作经历补提对象"
        value={kind}
        onChange={(value) => {
          setKind(value as "person" | "candidate");
          setResult(undefined);
        }}
        options={[
          { value: "person", label: "在职人员主库" },
          { value: "candidate", label: "候选人库" },
        ]}
      />
      <Space wrap>
        <Button type="primary" loading={mutation.pending} onClick={() => runBatch(0)}>
          开始批量补提
        </Button>
        {result?.has_more && (
          <Button loading={mutation.pending} onClick={() => runBatch(result.last_id)}>
            继续下一批
          </Button>
        )}
      </Space>
      {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
      {result && (
        <Alert
          type="success"
          showIcon
          title={`已完成 ${result.pages} 页扫描：共扫描 ${result.scanned} 条，新投递 ${result.scheduled} 个提取任务`}
          description={
            result.has_more
              ? "后续仍有存量记录未扫描，可点击「继续下一批」。"
              : "当前范围内已扫描完毕。"
          }
        />
      )}
    </Space>
  );
}

function PersonnelAttachmentsTab({ onDeny }: { onDeny?: (error: Error) => void }) {
  const [preview, setPreview] = useState<Schema["PersonnelAttachmentBackfillOut"]>();
  const [applied, setApplied] = useState<Schema["PersonnelAttachmentBackfillOut"]>();
  const previewMutation = useMutation(onDeny);
  const applyMutation = useMutation(onDeny);

  const run = (apply: boolean, afterId: number) => {
    const runner = apply ? applyMutation : previewMutation;
    if (!apply) setApplied(undefined);
    void runner.run(
      () =>
        hrApi.backfillPersonnelSourceAttachments({
          apply,
          after_id: afterId,
          limit: 200,
        }),
      (summary) => {
        if (apply) {
          setApplied(summary);
          setPreview(summary);
        } else {
          setPreview(summary);
        }
      },
    );
  };

  const error = applyMutation.error || previewMutation.error;
  const cursor = (applied ?? preview)?.after_id ?? 0;

  return (
    <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
      <Typography.Paragraph type="secondary" style={{ marginBottom: 0 }}>
        按当前已校验的飞书 108 字段人员快照，批量检查并排队归档历史人员附件（身份证、学历证明等）到本地存储。
      </Typography.Paragraph>
      <Space wrap>
        <Button loading={previewMutation.pending} onClick={() => run(false, 0)}>
          预检待归档快照
        </Button>
        <Button
          type="primary"
          loading={applyMutation.pending}
          onClick={() => run(true, 0)}
        >
          排队补齐附件（本批最多 200 人）
        </Button>
        {(applied?.has_more || preview?.has_more) && (
          <Button
            loading={applyMutation.pending}
            onClick={() => run(true, cursor)}
          >
            继续排队下一批
          </Button>
        )}
      </Space>
      {error && <Alert type="error" showIcon title={error.message} />}
      {preview && !applied && (
        <Alert
          type="info"
          showIcon
          title={`预检命中 ${preview.matched} 份已校验人员快照`}
          description={
            preview.has_more
              ? "当前仅预览前 200 份，点击「排队补齐附件」即可开始后台归档。"
              : "确认无误后点击「排队补齐附件」触发后台归档。"
          }
        />
      )}
      {applied && (
        <Alert
          type="success"
          showIcon
          title={`已为 ${applied.matched} 份人员快照排队附件归档`}
          description={
            applied.has_more
              ? "后续仍有更多人员快照，可点击「继续排队下一批」。"
              : "当前批次已全部提交后台归档队列。"
          }
        />
      )}
    </Space>
  );
}

export function PeopleMaintenanceModal({
  open,
  onClose,
  onChanged,
  onDeny,
}: {
  open: boolean;
  onClose: () => void;
  onChanged: () => void;
  onDeny?: (error: Error) => void;
}) {
  return (
    <Modal
      open={open}
      title="人事数据维护与批量补齐"
      width={680}
      onCancel={onClose}
      footer={<Button onClick={onClose}>关闭</Button>}
      destroyOnHidden
    >
      <Tabs
        destroyOnHidden
        items={[
          {
            key: "employment",
            label: "飞书任职状态同步",
            children: <EmploymentSyncTab onChanged={onChanged} onDeny={onDeny} />,
          },
          {
            key: "work-experience",
            label: "工作经历批量补提",
            children: <WorkExperienceTab onDeny={onDeny} />,
          },
          {
            key: "attachments",
            label: "人员附件归档补齐",
            children: <PersonnelAttachmentsTab onDeny={onDeny} />,
          },
        ]}
      />
    </Modal>
  );
}
