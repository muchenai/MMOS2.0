import { Alert, Button, Form, Input, Modal, Space } from "antd";
import { useEffect, useRef, useState } from "react";
import { useMutation } from "../../shared/resource";
import { applicationApi, type Application } from "./api";

export interface ApplicationReviewPanelProps {
  application: Application;
  onReviewed: (application: Application) => void;
  onDenied: (error: Error) => void;
}

interface ReturnFormValues {
  reason: string;
}

export function ApplicationReviewPanel({
  application,
  onReviewed,
  onDenied,
}: ApplicationReviewPanelProps) {
  const [returnOpen, setReturnOpen] = useState(false);
  const [form] = Form.useForm<ReturnFormValues>();
  const mutation = useMutation(onDenied);
  const approval = useRef<ReturnType<typeof Modal.confirm> | null>(null);
  const approvalGeneration = useRef(0);

  useEffect(
    () => () => {
      approvalGeneration.current += 1;
      approval.current?.destroy();
      approval.current = null;
    },
    [application.id, application.status, application.version],
  );

  if (application.status !== "SUBMITTED") return null;

  const approve = () => {
    approvalGeneration.current += 1;
    const generation = approvalGeneration.current;
    approval.current?.destroy();
    approval.current = Modal.confirm({
      title: "确认通过立项申请？",
      content: "通过后将按当前申请创建项目。",
      okText: "确认通过",
      cancelText: "取消",
      onOk: () => {
        if (generation !== approvalGeneration.current) return;
        return mutation.run(
          () =>
            applicationApi.review(application.id, {
              version: application.version,
              decision: "APPROVE",
              reason: "",
            }),
          onReviewed,
        );
      },
    });
  };

  const returnApplication = ({ reason }: ReturnFormValues) => {
    void mutation.run(
      () =>
        applicationApi.review(application.id, {
          version: application.version,
          decision: "RETURN",
          reason,
        }),
      (reviewed) => {
        setReturnOpen(false);
        form.resetFields();
        onReviewed(reviewed);
      },
    );
  };

  return (
    <>
      {mutation.error && !returnOpen && (
        <Alert
          type="error"
          showIcon
          title={mutation.error.message}
          style={{ marginBottom: 16 }}
        />
      )}
      <Space wrap>
        <Button type="primary" loading={mutation.pending} onClick={approve}>
          通过申请
        </Button>
        <Button
          danger
          loading={mutation.pending}
          onClick={() => setReturnOpen(true)}
        >
          退回申请
        </Button>
      </Space>
      <Modal
        title="退回申请"
        open={returnOpen}
        okText="确认退回"
        cancelText="取消"
        okButtonProps={{ danger: true, loading: mutation.pending }}
        cancelButtonProps={{ disabled: mutation.pending }}
        onOk={() => form.submit()}
        onCancel={() => {
          if (!mutation.pending) setReturnOpen(false);
        }}
      >
        {mutation.error && (
          <Alert
            type="error"
            showIcon
            title={mutation.error.message}
            style={{ marginBottom: 16 }}
          />
        )}
        <Form<ReturnFormValues>
          form={form}
          layout="vertical"
          onFinish={returnApplication}
        >
          <Form.Item
            name="reason"
            label="退回原因"
            rules={[{ required: true, message: "请填写退回原因" }]}
          >
            <Input.TextArea rows={4} />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
