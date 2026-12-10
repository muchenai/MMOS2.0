import { Button, Card, Typography } from "antd";

/** Keep existing bookmarks useful without keeping a duplicate editor. */
export function OperatingSourcesPage({ canManageCalendar, navigate }: { canManageCalendar: boolean; navigate: (path: string) => void }) {
  return (
    <section aria-label="配置入口已调整" style={{ maxWidth: 960, display: "grid", gap: 16 }}>
      <div>
        <Typography.Title level={3} style={{ marginTop: 0, marginBottom: 8 }}>
          经营数据配置入口
        </Typography.Title>
        <Typography.Paragraph type="secondary" style={{ marginBottom: 0 }}>
          经营数据源、项目计价参数及外部费率已统一收口至「项目主库」，公司年度工作日与节假日基线在「公司工作日历」维护。原书签入口保留下方直达卡片。
        </Typography.Paragraph>
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 16 }}>
        <Card size="small" title="项目主库与项目参数">
          <Typography.Paragraph type="secondary">
            配置项目产出同步来源、客户报价单价、内部与外部人员成本费率及月度基准天数。
          </Typography.Paragraph>
          <Button type="primary" onClick={() => navigate("/projects")}>前往项目主库</Button>
        </Card>
        {canManageCalendar && (
          <Card size="small" title="公司工作日历">
            <Typography.Paragraph type="secondary">
              维护公司年度工作日、调休与法定节假日安排，用于经营看板与周报成本按日分摊。
            </Typography.Paragraph>
            <Button onClick={() => navigate("/company-calendar")}>公司工作日历</Button>
          </Card>
        )}
      </div>
    </section>
  );
}
