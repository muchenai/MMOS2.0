import { Descriptions, Typography } from "antd";
import { ObjectDetailPage } from "@mmos/ui";
import type { Schema } from "../features/projects/api";

export function AccountPage({ user }: { user: Schema["SessionUser"] }) {
  return (
    <ObjectDetailPage
      title="我的账号"
      description="身份信息由公司人员资料和飞书认证共同确认。"
    >
      <Typography.Paragraph><Typography.Link href="/cli/devices">管理我的 CLI 委托</Typography.Link></Typography.Paragraph>
      <Typography.Paragraph><Typography.Link href="/cli/files">清理我的 CLI 文件</Typography.Link></Typography.Paragraph>
      <Descriptions
        bordered
        column={1}
        items={[
          { key: "name", label: "姓名", children: user.display_name },
          { key: "employee", label: "员工编号", children: user.employee_no },
          { key: "login", label: "登录方式", children: "飞书单点登录" },
        ]}
      />
    </ObjectDetailPage>
  );
}
