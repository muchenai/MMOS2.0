import { useState } from 'react';
import { Alert, Button, Form, Input, Modal } from 'antd';
import { HistoricalPersonImport } from './HistoricalPersonImport';
import { api } from '../projects/api';
import { useMutation } from '../projects/useResource';

export function HistoricalPersonCheck({ onClose, onImported }: { onClose: () => void; onImported: (id: number) => void }) {
  const mutation = useMutation();
  const [sourceReady, setSourceReady] = useState(false);
  const [checkedNumber, setCheckedNumber] = useState('');
  const [alreadyRecorded, setAlreadyRecorded] = useState<boolean>();
  return (
    <Modal title="历史人员补录预检" open onCancel={onClose} footer={null}>
      <Form<{ employeeNo: string }>
        layout="vertical"
        onValuesChange={() => setAlreadyRecorded(undefined)}
        onFinish={({ employeeNo }) => void mutation.run(
          () => api.checkHistoricalPerson(employeeNo.trim()),
          result => { setAlreadyRecorded(result.already_recorded); setSourceReady(result.source_ready); setCheckedNumber(employeeNo.trim()); },
        )}
      >
        <Form.Item name="employeeNo" label="原员工编号" rules={[
          { required: true, message: '请输入原员工编号' },
          { pattern: /^MCE[0-9]+$/, message: '请输入 MCE 开头的原员工编号' },
        ]}>
          <Input disabled={mutation.pending} maxLength={64} />
        </Form.Item>
        <Button type="primary" htmlType="submit" loading={mutation.pending}>核对主库</Button>
      </Form>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      {!mutation.error && alreadyRecorded !== undefined && <Alert
        type="info"
        title={alreadyRecorded ? '该编号已有人员档案，请核对原档案' : '主库暂无此编号，仍需核验来源、身份和历史任职'}
      />}
      {alreadyRecorded === false && !sourceReady && !mutation.pending && !mutation.error && <Alert type="warning" title="历史来源尚未接通，暂不能正式补录" />}
      {alreadyRecorded === false && sourceReady && !mutation.pending && !mutation.error && <HistoricalPersonImport key={checkedNumber} employeeNo={checkedNumber} onImported={onImported} />}
    </Modal>
  );
}
