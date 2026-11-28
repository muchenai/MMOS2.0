import { useCallback } from "react";
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Form,
  Input,
  Radio,
  Select,
  Space,
  Typography,
} from "antd";
import { projectTrainingApi, type CheckoutInput } from "./projectTrainingApi";
import { useMutation, useResource } from "../projects/useResource";

export function TrainingCheckoutPage() {
  const session = useResource(
    useCallback((signal: AbortSignal) => projectTrainingApi.session(signal), []),
  );
  const mutation = useMutation();
  const [form] = Form.useForm<CheckoutInput>();
  const intention = Form.useWatch("intention", form);
  const data = session.data;
  const submission = data?.submission;
  return (
    <main style={{ maxWidth: 600, margin: "40px auto", padding: "0 16px" }}>
      <Card loading={session.loading}>
        <Typography.Title level={2}>新人培训签退</Typography.Title>
        {session.error && (
          <Alert
            type="error"
            title={session.error.message}
            action={<Button onClick={session.reload}>重试</Button>}
          />
        )}
        {new URLSearchParams(window.location.search).has("error") && !data?.authenticated && (
          <Alert type="error" title="飞书授权未完成，请重新授权" />
        )}
        {data && !data.authenticated && (
          <Space orientation="vertical" size="middle">
            <Typography.Paragraph>
              请使用本人飞书账号签退。每个账号只能成功提交一次。
            </Typography.Paragraph>
            {!data.configured && (
              <Alert type="warning" title="飞书签退授权正在配置，请联系培训组织人员" />
            )}
            <Button
              type="primary"
              disabled={!data.configured}
              href="/api/v1/hr/training-checkout/oauth/start"
            >
              使用飞书授权
            </Button>
          </Space>
        )}
        {submission && (
          <>
            <Alert
              type="success"
              showIcon
              title="签退已保存"
              description={
                submission.match_state === "matched"
                  ? "已关联候选人，请按培训安排继续。"
                  : "培训组织人员将核对候选人关联，请保留本次提交。"
              }
            />
            <Descriptions
              column={1}
              items={[
                { key: "name", label: "姓名", children: submission.name },
                { key: "place", label: "培训地点", children: submission.training_location },
                {
                  key: "intention",
                  label: "培训意向",
                  children: submission.intention === "participate" ? "参与项目培训" : "放弃培训",
                },
                ...(submission.decline_reason
                  ? [{ key: "reason", label: "放弃原因", children: submission.decline_reason }]
                  : []),
              ]}
            />
          </>
        )}
        {data?.authenticated && !submission && (
          <Form
            form={form}
            layout="vertical"
            onFinish={(values) => {
              void mutation.run(() => projectTrainingApi.submitCheckout(values), session.reload);
            }}
            disabled={mutation.pending}
          >
            <Form.Item
              name="name"
              label="姓名"
              rules={[{ required: true, whitespace: true, message: "请填写姓名" }]}
            >
              <Input maxLength={128} />
            </Form.Item>
            <Form.Item
              name="phone"
              label="电话号码"
              extra="须与招聘面试登记一致"
              rules={[{ required: true, message: "请填写电话号码" }]}
            >
              <Input type="tel" maxLength={64} />
            </Form.Item>
            <Form.Item
              name="training_location"
              label="培训地点"
              rules={[{ required: true, message: "请选择实际培训场地" }]}
            >
              <Select options={data.locations.map((value) => ({ value, label: value }))} />
            </Form.Item>
            <Form.Item
              name="intention"
              label="培训意向"
              rules={[{ required: true, message: "请选择培训意向" }]}
            >
              <Radio.Group
                options={[
                  { value: "participate", label: "参与项目培训" },
                  { value: "decline", label: "放弃培训" },
                ]}
              />
            </Form.Item>
            {intention === "decline" && (
              <Form.Item
                name="decline_reason"
                label="放弃原因"
                rules={[{ required: true, whitespace: true, message: "请填写放弃原因" }]}
              >
                <Input.TextArea maxLength={2000} rows={3} />
              </Form.Item>
            )}
            <Form.Item name="language" label="对应语言">
              <Select
                allowClear
                options={data.languages.map((value) => ({ value, label: value }))}
              />
            </Form.Item>
            {mutation.error && <Alert type="error" title={mutation.error.message} />}
            <Button type="primary" htmlType="submit" loading={mutation.pending}>
              确认签退
            </Button>
          </Form>
        )}
      </Card>
    </main>
  );
}
