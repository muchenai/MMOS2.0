import { useState } from "react";
import { Alert, Button, Form } from "antd";
import { ObjectDetailPage } from "@mmos/ui";
import { api, type Capabilities, type Schema } from "./api";
import { RemoteSelect } from "./RemoteSelect";
import { useMutation } from "./useResource";
import { hasBusinessAccess, canOperate } from "./permissions";

export function PersonLinksPage({
  capabilities,
}: {
  capabilities: Capabilities;
}) {
  const mutation = useMutation();
  const [linked, setLinked] = useState(false);
  const [form] = Form.useForm();
  const canSearchHrPeople = hasBusinessAccess(capabilities, "hr.view_people");
  const canSearchProjectPeople = capabilities.permissions_mode === "LEGACY" ? capabilities.manage_all_projects : canOperate(capabilities, "annotation.reassign_project");
  return (
    <ObjectDetailPage
      title="身份关联"
      description="将已开通并完成飞书身份验证的账号关联到内部人员。"
    >
      <Alert
        type="info"
        title="仅允许员工编号一致的合法身份关联；不会创建账号，也不会按姓名或邮箱自动匹配。已有冲突关联会被拒绝。"
      />
      <Form
        form={form}
        layout="vertical"
        onValuesChange={() => setLinked(false)}
        onFinish={(values: Schema["PersonLinkInput"]) =>
          void mutation.run(
            () => api.link(values),
            () => {
              form.resetFields();
              setLinked(true);
            },
          )
        }
      >
        <Form.Item
          name="user_id"
          label="已开通账号"
          rules={[{ required: true, message: "请选择账号" }]}
        >
          <RemoteSelect kind="users" />
        </Form.Item>
        <Form.Item
          name="person_id"
          label="关联人员"
          rules={[{ required: true, message: "请选择人员" }]}
        >
          {canSearchHrPeople ? (
            <RemoteSelect kind="hrPeople" />
          ) : canSearchProjectPeople ? (
            <RemoteSelect kind="people" />
          ) : (
            <RemoteSelect kind="linkPeople" />
          )}
        </Form.Item>
        {!canSearchHrPeople && !canSearchProjectPeople && (
          <Alert
            type="info"
            title="按姓名或工号选择已开通账号对应的人员；保存时仍会校验飞书身份与员工编号。"
          />
        )}
        {mutation.error && (
          <Alert type="error" title={mutation.error.message} />
        )}
        {linked && <Alert type="success" title="身份关联已保存" />}
        <Button type="primary" htmlType="submit" loading={mutation.pending}>
          保存身份关联
        </Button>
      </Form>
    </ObjectDetailPage>
  );
}
