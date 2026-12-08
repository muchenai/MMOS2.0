import { useCallback, useState } from "react";
import { Alert, Button, Form, Input, Modal } from "antd";
import { parseTrainingDays, projectTrainingApi, TRAINING_DAYS_ERROR } from "./projectTrainingApi";
import { useMutation, useResource } from "../projects/useResource";

export function ProjectTrainingPolicy({ projectId }: { projectId: number }) {
  const [open, setOpen] = useState(false);
  const policy = useResource(
    useCallback((signal: AbortSignal) => projectTrainingApi.policy(projectId, signal), [projectId]),
    { refreshOnPermissionsChanged: true },
  );
  const mutation = useMutation(policy.deny);
  if (!policy.data?.can_configure) return null;
  return (
    <>
      <Button onClick={() => setOpen(true)}>培训周期配置</Button>
      {open && (
        <Modal
          open
          title="项目培训周期"
          footer={null}
          onCancel={() => !mutation.pending && setOpen(false)}
        >
          <Form<{ days: string }>
            key={policy.data.version}
            layout="vertical"
            initialValues={{ days: String(policy.data.days) }}
            onFinish={({ days }) => {
              const parsed = parseTrainingDays(days);
              if (parsed === null) return;
              void mutation.run(
                () =>
                  projectTrainingApi.savePolicy(projectId, {
                    days: parsed,
                    expected_version: policy.data!.version,
                  }),
                () => {
                  setOpen(false);
                  policy.reload();
                },
              );
            }}
          >
            <Form.Item
              name="days"
              label="培训工作日天数"
              required
              extra="仅影响之后首次提交签退的新人，未配置时为 3 天（范围 1～365）。"
              rules={[
                {
                  validator: (_: unknown, value: unknown) =>
                    parseTrainingDays(value) !== null
                      ? Promise.resolve()
                      : Promise.reject(new Error(TRAINING_DAYS_ERROR)),
                },
              ]}
            >
              <Input inputMode="numeric" style={{ width: "100%" }} />
            </Form.Item>
            {mutation.error && <Alert type="error" title={mutation.error.message} />}
            <Button type="primary" htmlType="submit" loading={mutation.pending}>
              保存配置
            </Button>
          </Form>
        </Modal>
      )}
    </>
  );
}
