import { Alert, Button, Table } from 'antd';
import type { Row } from './api';

export function ReconciliationEvidence({ row, navigate }: { row: Row; navigate?: (path: string) => void }) {
  return (
    <>
      {row.reason === 'CROSS_PROJECT_HOURS' && (
        <Alert type="info" title="跨项目当日总工时超过 8 小时，请核对本项目出勤。" />
      )}
      {row.reason === 'IDENTITY_UNVERIFIED' && (
        <Alert
          type="warning"
          title="人员身份或工号未匹配人员主库：系统已保留原始来源记录，不凭姓名猜测也不派发给任意 PM。"
          action={
            navigate && row.project_id ? (
              <Button size="small" onClick={() => navigate(`/outputs/projects/${row.project_id}`)}>
                查看产出同步诊断
              </Button>
            ) : undefined
          }
        />
      )}
      <Table
        rowKey="evidence_id"
        size="small"
        pagination={false}
        scroll={{ x: 560 }}
        dataSource={row.details}
        columns={[
          { title: '业务日期', dataIndex: 'work_date' },
          { title: '本项目工时', dataIndex: 'attendance_hours' },
          { title: '来源工号', render: (_, r) => r.source_employee_no || '—' },
          { title: '证据编号', dataIndex: 'evidence_id' },
          { title: '证据版本', dataIndex: 'source_version' },
          { title: '来源修订编号', render: (_, r) => r.source_revision_id ?? '—' },
          { title: '上版证据 / 工时', render: (_, r) => r.previous_evidence_id ? `#${r.previous_evidence_id} / ${r.previous_hours ?? '—'}` : '—' },
          { title: '复核状态', render: (_, r) => r.current_reason === 'SUPERSEDED' ? '已被更正替代' : r.resolved ? '已解决' : r.pending ? '已提交待原 PM 确认' : '待复核' },
        ]}
      />
    </>
  );
}
