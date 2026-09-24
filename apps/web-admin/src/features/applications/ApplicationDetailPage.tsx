import { useCallback, useState } from "react";
import { Alert, Button, Descriptions, Form, Input, Space, Tag } from "antd";
import { ObjectDetailPage } from "@enterprise-erp/ui";
import { ResourceState, useMutation, useResource } from "../../shared/resource";
import {
  applicationApi,
  type Application,
  type ApplicationStatus,
  type ApplicationUpdate,
} from "./api";
import { ApplicationReviewPanel } from "./ApplicationReviewPanel";

const statusLabels: Record<ApplicationStatus, string> = {
  EDITING: "编辑中",
  SUBMITTED: "待审核",
  RETURNED: "已退回",
  APPROVED: "已通过",
  WITHDRAWN: "已撤回",
  CREATED: "已创建项目",
};

function snapshotText(application: Application, key: string): string {
  const value = application.snapshot[key];
  return typeof value === "string" || typeof value === "number"
    ? String(value)
    : "";
}

function projectName(application: Application): string {
  return (
    snapshotText(application, "project_name") ||
    snapshotText(application, "name") ||
    "立项申请"
  );
}

function submittedAt(application: Application): string {
  return application.submitted_at
    ? new Date(application.submitted_at).toLocaleString("zh-CN", {
        hour12: false,
      })
    : "-";
}

function reviewText(application: Application): string {
  const review = application.review;
  if (!review) return "-";
  const decision =
    review.decision === "APPROVE" || review.decision === "APPROVED"
      ? "通过"
      : review.decision === "RETURN" || review.decision === "RETURNED"
        ? "退回"
        : "已审核";
  const reason = typeof review.reason === "string" ? review.reason : "";
  return reason ? `${decision} · ${reason}` : decision;
}

export interface ApplicationDetailPageProps {
  id: number;
  manageAll: boolean;
  navigate: (path: string) => void;
}

export function ApplicationDetailPage(props: ApplicationDetailPageProps) {
  return <ApplicationDetail key={props.id} {...props} />;
}

function ApplicationDetail({
  id,
  manageAll,
  navigate,
}: ApplicationDetailPageProps) {
  const state = useResource(
    useCallback(
      (signal: AbortSignal) => applicationApi.detail(id, signal),
      [id],
    ),
  );
  const [editing, setEditing] = useState(false);
  const [reviewed, setReviewed] = useState<Application>();
  const deny = (error: Error) => {
    setEditing(false);
    setReviewed(undefined);
    state.deny(error);
  };
  // Requests belong to the application, even if refresh removes the review panel.
  const mutation = useMutation(deny);

  const refresh = () => {
    setEditing(false);
    setReviewed(undefined);
    state.reload();
  };

  if (!state.data)
    return <ResourceState error={state.error} reload={refresh} />;

  const application =
    reviewed?.id === state.data.id && reviewed.version >= state.data.version
      ? reviewed
      : state.data;
  const ownerActions = !manageAll;
  const editable =
    ownerActions &&
    (application.status === "EDITING" || application.status === "RETURNED");
  const withdrawable = ownerActions && (editable || application.status === "SUBMITTED");
  const reviewable = manageAll && application.status === "SUBMITTED";

  return (
    <ObjectDetailPage
      title={projectName(application)}
      description={`申请 #${application.id} · 来源需求 ${application.requirement_name}`}
      actions={
        <Space wrap>
          <Button
            onClick={() =>
              navigate(manageAll ? "/applications" : "/available-requirements")
            }
          >
            {manageAll ? "返回立项审核" : "返回需求池"}
          </Button>
          <Button onClick={refresh}>刷新申请</Button>
          {application.project_id !== null && (
            <Button
              type="primary"
              onClick={() => navigate(`/projects/${application.project_id}`)}
            >
              查看项目
            </Button>
          )}
          {editable && (
            <Button onClick={() => setEditing((value) => !value)}>
              {editing ? "取消编辑" : "编辑申请"}
            </Button>
          )}
          {editable && (
            <Button
              type="primary"
              loading={mutation.pending}
              onClick={() =>
                void mutation.run(
                  () => applicationApi.submit(id, application.version),
                  refresh,
                )
              }
            >
              提交审核
            </Button>
          )}
          {withdrawable && (
            <Button
              danger
              loading={mutation.pending}
              onClick={() =>
                void mutation.run(
                  () =>
                    applicationApi.withdraw(
                      id,
                      application.version,
                      "PM 撤回申请",
                    ),
                  refresh,
                )
              }
            >
              撤回申请
            </Button>
          )}
        </Space>
      }
    >
      <Descriptions
        bordered
        items={[
          {
            key: "status",
            label: "状态",
            children: <Tag>{statusLabels[application.status]}</Tag>,
          },
          {
            key: "requirement",
            label: "需求名称",
            children: application.requirement_name,
          },
          {
            key: "pm",
            label: "责任 PM",
            children: `${application.responsible_pm_name} · ${application.responsible_pm_employee_no}`,
          },
          {
            key: "applicant",
            label: "申请人",
            children: application.applicant_display_name,
          },
          {
            key: "submitted_at",
            label: "提交时间",
            children: submittedAt(application),
          },
          {
            key: "review",
            label: "审核结果",
            children: reviewText(application),
          },
          {
            key: "project_code",
            label: "项目编号",
            children: application.project_code ?? "-",
          },
          {
            key: "version",
            label: "版本",
            children: application.version,
          },
        ]}
      />
      {mutation.error && !reviewable && (
        <Alert
          type="error"
          showIcon
          title={mutation.error.message}
          style={{ marginTop: 16 }}
        />
      )}
      {editing ? (
        <Form<ApplicationUpdate>
          layout="vertical"
          initialValues={{
            project_name: projectName(application),
            purpose: snapshotText(application, "purpose"),
            version: application.version,
          }}
          onFinish={(values) =>
            void mutation.run(
              () =>
                applicationApi.update(id, {
                  ...values,
                  version: application.version,
                }),
              refresh,
            )
          }
          style={{ marginTop: 16 }}
        >
          <Form.Item
            name="project_name"
            label="项目名称"
            rules={[{ required: true }]}
          >
            <Input />
          </Form.Item>
          <Form.Item
            name="purpose"
            label="创建用途"
            rules={[{ required: true }]}
          >
            <Input.TextArea />
          </Form.Item>
          <Button type="primary" htmlType="submit" loading={mutation.pending}>
            保存申请
          </Button>
        </Form>
      ) : (
        <Descriptions
          bordered
          column={1}
          style={{ marginTop: 16 }}
          items={[
            {
              key: "name",
              label: "项目名称",
              children: projectName(application),
            },
            {
              key: "purpose",
              label: "创建用途",
              children: snapshotText(application, "purpose") || "-",
            },
          ]}
        />
      )}
      {reviewable && (
        <div style={{ marginTop: 16 }}>
          <ApplicationReviewPanel
            application={application}
            onReviewed={setReviewed}
            mutation={mutation}
          />
        </div>
      )}
    </ObjectDetailPage>
  );
}
