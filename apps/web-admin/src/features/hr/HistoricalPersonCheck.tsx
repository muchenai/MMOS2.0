import { useState } from 'react';
import { Alert, Button, Descriptions, Form, Input, Modal, Space } from 'antd';
import { HistoricalPersonImport } from './HistoricalPersonImport';
import { api, type Schema } from '../projects/api';
import { useMutation } from '../projects/useResource';
import { employmentTypeLabel } from './employmentTypeLabels';

export function HistoricalPersonCheck({ onClose, onImported }: { onClose: () => void; onImported: (id: number) => void }) {
  const mutation = useMutation();
  const [sourceReady, setSourceReady] = useState(false);
  const [checkedNumber, setCheckedNumber] = useState('');
  const [alreadyRecorded, setAlreadyRecorded] = useState<boolean>();
  const [sourceEvidence, setSourceEvidence] = useState<Schema['HistoricalPersonSourceEvidence'] | null>(null);

  const verified = alreadyRecorded === false && sourceReady && (!sourceEvidence || sourceEvidence.status === 'verified');
  const sourceBlocked = alreadyRecorded === false && sourceReady && !!sourceEvidence && sourceEvidence.status !== 'verified';

  return (
    <Modal title="历史人员补录预检" width={680} open onCancel={onClose} footer={null}>
      <Space orientation="vertical" size="middle" style={{ width: '100%' }}>
        <Form<{ employeeNo: string }>
          layout="vertical"
          onValuesChange={() => {
            setAlreadyRecorded(undefined);
            setSourceEvidence(null);
          }}
          onFinish={({ employeeNo }) => void mutation.run(
            () => api.checkHistoricalPerson(employeeNo.trim()),
            result => {
              setAlreadyRecorded(result.already_recorded);
              setSourceReady(result.source_ready);
              setSourceEvidence(result.source_evidence ?? null);
              setCheckedNumber(employeeNo.trim());
            },
          )}
        >
          <Form.Item name="employeeNo" label="原员工编号" rules={[
            { required: true, message: '请输入原员工编号' },
            { pattern: /^MCE[0-9]+$/, message: '请输入 MCE 开头的原员工编号' },
          ]}>
            <Input disabled={mutation.pending} maxLength={64} placeholder="例如 MCE00001234" />
          </Form.Item>
          <Button type="primary" htmlType="submit" loading={mutation.pending}>核对主库</Button>
        </Form>

        {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}

        {!mutation.error && alreadyRecorded === true && (
          <Alert type="info" showIcon title="该编号已有人员档案，请核对原档案" />
        )}

        {!mutation.error && alreadyRecorded === false && !sourceReady && !mutation.pending && (
          <Alert type="warning" showIcon title="历史来源尚未接通，暂不能正式补录" />
        )}

        {!mutation.error && sourceBlocked && !mutation.pending && (
          <Alert
            type="warning"
            showIcon
            title="飞书可信来源核验未通过，暂不能补录"
            description={sourceEvidence.issue || '请先在飞书人员主库与企业通讯录中核对人员记录。'}
          />
        )}

        {!mutation.error && verified && !mutation.pending && (
          <>
            {sourceEvidence ? (
              <>
                <Alert
                  type="success"
                  showIcon
                  title="主库暂无此编号，且飞书人员主库与企业账号核验通过"
                  description="系统已自动带出飞书核验信息，请核对当前任职公司、部门、岗位及入职日期后预览提交。"
                />
                <Descriptions
                  size="small"
                  bordered
                  column={2}
                  items={[
                    { key: 'name', label: '飞书主库姓名', children: sourceEvidence.name || '—' },
                    { key: 'status', label: '飞书在职状态', children: sourceEvidence.employment_status || '—' },
                    { key: 'hire', label: '飞书入职日期', children: sourceEvidence.hire_date || '—' },
                    { key: 'type', label: '飞书用工类型', children: employmentTypeLabel(sourceEvidence.employment_type) || '—' },
                    ...(sourceEvidence.company_name ? [{ key: 'company', label: '飞书参考公司', children: sourceEvidence.company_name }] : []),
                    ...(sourceEvidence.department_name ? [{ key: 'dept', label: '飞书参考部门', children: sourceEvidence.department_name }] : []),
                    ...(sourceEvidence.position_name ? [{ key: 'pos', label: '飞书参考岗位', children: sourceEvidence.position_name }] : []),
                  ]}
                />
              </>
            ) : (
              <Alert type="info" showIcon title="主库暂无此编号，请核验来源、身份和历史任职后补录" />
            )}
            <HistoricalPersonImport
              key={checkedNumber}
              employeeNo={checkedNumber}
              evidence={sourceEvidence}
              onImported={onImported}
            />
          </>
        )}
      </Space>
    </Modal>
  );
}
