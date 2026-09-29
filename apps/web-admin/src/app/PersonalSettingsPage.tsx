import { Empty } from "antd";
import { ObjectDetailPage } from "@enterprise-erp/ui";

export function PersonalSettingsPage() {
  return (
    <ObjectDetailPage title="我的设置">
      <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无可配置的个人设置" />
    </ObjectDetailPage>
  );
}
