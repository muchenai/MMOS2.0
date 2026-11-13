import { Button, Space } from "antd";

/** Keep existing bookmarks useful without keeping a duplicate editor. */
export function OperatingSourcesPage({ canManageCalendar, navigate }: { canManageCalendar: boolean; navigate: (path: string) => void }) {
  return <section aria-label="配置入口已调整">

    <Space wrap style={{ marginTop: 16 }}>
      <Button type="primary" onClick={() => navigate("/projects")}>前往项目主库</Button>
      {canManageCalendar && <Button onClick={() => navigate("/company-calendar")}>公司工作日历</Button>}
    </Space>
  </section>;
}
