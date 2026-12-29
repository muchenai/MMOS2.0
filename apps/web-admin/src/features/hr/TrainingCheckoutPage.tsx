import { useCallback, useState } from "react";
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
  const [editing, setEditing] = useState(false);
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
        {data && !data.configured && (
          <Alert type="warning" title="新人签退暂未启用，请联系培训组织人员" />
        )}
        {submission && !editing && (
          <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
            <Alert
              type={submission.match_state === "matched" ? "success" : "warning"}
              showIcon
              title="签退已保存"
              description={
                submission.match_state === "matched"
                  ? "已关联候选人并标记为已签退，请按培训安排继续。"
                  : "暂未自动匹配到候选人，请核对姓名（须与招聘登记一致）和手机号；如信息有误可点下方「修改信息重填」。"
              }
            />
            <Descriptions
              column={1}
              items={[
                { key: "name", label: "姓名", children: submission.name },
                { key: "phone", label: "电话号码", children: submission.phone },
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
            {mutation.error && <Alert type="error" title={mutation.error.message} />}
            <Space wrap>
              {submission.match_state === "pending" && (
                <Button
                  type="primary"
                  disabled={mutation.pending}
                  onClick={() => {
                    form.setFieldsValue({
                      name: submission.name,
                      phone: submission.phone,
                      training_location: submission.training_location,
                      intention: submission.intention,
                      decline_reason: submission.decline_reason || undefined,
                      language: submission.language || undefined,
                    });
                    setEditing(true);
                  }}
                >
                  修改信息重填
                </Button>
              )}
              <Button
                loading={mutation.pending}
                onClick={() =>
                  void mutation.run(
                    () => projectTrainingApi.resetCheckoutSession(),
                    () => {
                      form.resetFields();
                      setEditing(false);
                      session.reload();
                    },
                  )
                }
              >
                为其他人签退
              </Button>
            </Space>
          </Space>
        )}
        {data?.configured && (!submission || editing) && (
          <Form
            form={form}
            layout="vertical"
            onFinish={(values) => {
              if (editing) {
                void mutation.run(
                  () => projectTrainingApi.updateCheckout(values),
                  () => {
                    setEditing(false);
                    session.reload();
                  },
                );
              } else {
                void mutation.run(() => projectTrainingApi.submitCheckout(values), session.reload);
              }
            }}
            disabled={mutation.pending}
          >
            <Typography.Paragraph type="secondary">
              请填写本人姓名与面试登记一致的电话号码完成签退。每人仅需提交一次。
            </Typography.Paragraph>
            <Form.Item
              name="name"
              label="姓名"
              rules={[{ required: true, whitespace: true, message: "请填写姓名" }]}
            >
              <Input maxLength={128} placeholder="请输入真实姓名" />
            </Form.Item>
            <Form.Item
              name="phone"
              label="电话号码"
              extra="须与招聘面试登记一致"
              rules={[{ required: true, message: "请填写电话号码" }]}
            >
              <Input type="tel" maxLength={64} placeholder="请输入 11 位手机号" />
            </Form.Item>
            <Form.Item
              name="training_location"
              label="培训地点"
              rules={[{ required: true, message: "请选择实际培训场地" }]}
            >
              <Select
                placeholder="请选择培训地点"
                options={data.locations.map((value) => ({ value, label: value }))}
              />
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
                <Input.TextArea maxLength={2000} rows={3} placeholder="请说明放弃本次培训的原因" />
              </Form.Item>
            )}
            <Form.Item name="language" label="对应语言">
              <Select
                allowClear
                placeholder="选填，请选择对应语言"
                options={data.languages.map((value) => ({ value, label: value }))}
              />
            </Form.Item>
            {mutation.error && <Alert type="error" title={mutation.error.message} />}
            <Space wrap>
              <Button type="primary" htmlType="submit" loading={mutation.pending}>
                {editing ? "保存并重新提交" : "确认签退"}
              </Button>
              {editing && (
                <Button disabled={mutation.pending} onClick={() => setEditing(false)}>
                  取消修改
                </Button>
              )}
            </Space>
          </Form>
        )}
      </Card>
    </main>
  );
}
