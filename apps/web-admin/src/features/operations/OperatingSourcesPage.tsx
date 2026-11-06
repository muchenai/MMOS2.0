import { Alert, Button, Space } from "antd";

/** Keep existing bookmarks useful without keeping a duplicate editor. */
export function OperatingSourcesPage({ canManageCalendar, navigate }: { canManageCalendar: boolean; navigate: (path: string) => void }) {
  return <section aria-label="配置入口已调整">
    <Alert type="info" showIcon title="配置入口已调整" description="项目计费参数已移至项目主库 → 项目详情 → 规则与经营。公司工作日历已移至组织管理。" />
    <Space wrap style={{ marginTop: 16 }}>
      <Button type="primary" onClick={() => navigate("/projects")}>前往项目主库</Button>
      {canManageCalendar && <Button onClick={() => navigate("/company-calendar")}>公司工作日历</Button>}
    </Space>
  </section>;
}
