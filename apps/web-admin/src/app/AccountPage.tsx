import { Button, Card, Descriptions, Space } from "antd";
import { ObjectDetailPage, PersonAvatar } from "@mmos/ui";
import type { Schema } from "../features/projects/api";
import { spaLinkProps } from "../shared/navigation/spaLink";

export function AccountPage({ user, navigate }: { user: Schema["SessionUser"]; navigate?: (path: string) => void }) {
  return (
    <ObjectDetailPage
      title="我的账号"
      description="身份信息由公司人员资料和飞书认证共同确认。"
      actions={
        <Space wrap>
          <Button {...spaLinkProps("/cli/devices", navigate)}>管理我的 CLI 委托</Button>
          <Button {...spaLinkProps("/cli/files", navigate)}>清理我的 CLI 文件</Button>
        </Space>
      }
    >
      <Card>
        <Descriptions
          bordered
          column={1}
          items={[
            { key: "name", label: "姓名", children: (
              <Space size={12}>
                <PersonAvatar name={user.display_name} src={user.avatar_url} size={56} />
                {user.display_name}
              </Space>
            ) },
            { key: "employee", label: "员工编号", children: user.employee_no },
            { key: "login", label: "登录方式", children: "飞书单点登录" },
          ]}
        />
      </Card>
    </ObjectDetailPage>
  );
}
