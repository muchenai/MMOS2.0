import {
  ApartmentOutlined,
  AuditOutlined,
  DollarOutlined,
  ProjectOutlined,
  RobotOutlined,
  TeamOutlined,
} from '@ant-design/icons';
import { Card, Col, Layout, Row, Space, Tag, Typography } from 'antd';
import { SystemBoundaryTable } from '../features/system-overview/SystemBoundaryTable';

const { Header, Content } = Layout;

const capabilities = [
  { title: '组织与权限', icon: <ApartmentOutlined />, note: '飞书SSO、组织、角色与数据范围' },
  { title: '人事管理', icon: <TeamOutlined />, note: '员工档案与入转调离历史' },
  { title: '标注项目', icon: <ProjectOutlined />, note: '批次、分配、产量、工时、质检与交付' },
  { title: '薪资核算', icon: <DollarOutlined />, note: '采集、试算、复核、锁定与历史' },
  { title: '轻量审批与审计', icon: <AuditOutlined />, note: '固定流程、权限校验和全程留痕' },
  { title: '受控 Assistant', icon: <RobotOutlined />, note: '复用ERP身份、服务和审计' },
];

export function App() {
  return (
    <Layout className="app-shell">
      <Header className="app-header">
        <Space size="middle">
          <Typography.Title level={3} className="app-title">
            Enterprise ERP
          </Typography.Title>
          <Tag color="cyan">Architecture Baseline</Tag>
        </Space>
      </Header>
      <Content className="app-content">
        <div className="hero">
          <Typography.Text className="eyebrow">ERP + AGENT</Typography.Text>
          <Typography.Title>为单人开发收敛的企业经营管理 ERP</Typography.Title>
          <Typography.Paragraph className="hero-copy">
            人事、标注项目、薪资和固定审批统一由 Django 模块化单体管理；Assistant
            服从同一套权限、数据范围、领域服务和审计规则。
          </Typography.Paragraph>
        </div>

        <Row gutter={[16, 16]}>
          {capabilities.map((item) => (
            <Col xs={24} sm={12} xl={6} key={item.title}>
              <Card className="capability-card">
                <Space orientation="vertical" size={12}>
                  <span className="capability-icon">{item.icon}</span>
                  <Typography.Title level={4}>{item.title}</Typography.Title>
                  <Typography.Text type="secondary">{item.note}</Typography.Text>
                </Space>
              </Card>
            </Col>
          ))}
        </Row>

        <Card title="系统职责边界" className="boundary-card">
          <SystemBoundaryTable />
        </Card>
      </Content>
    </Layout>
  );
}
