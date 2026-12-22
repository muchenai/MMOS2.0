import { useCallback, useState } from 'react';
import { Alert, DatePicker, Form, Input, Modal, Select, Typography, message } from 'antd';
import type { Dayjs } from 'dayjs';
import { useMutation, useResource } from '../projects/useResource';
import {
  contractDispatchApi,
  type ExternalFadadaClaimOut,
  type ResolvedBatchPerson,
} from './contractDispatchApi';

export interface ExternalFadadaClaimModalProps {
  open: boolean;
  onClose: () => void;
  onClaimed?: (result: ExternalFadadaClaimOut) => void;
}

function ExternalFadadaClaimModalBody({
  onClose,
  onClaimed,
}: {
  onClose: () => void;
  onClaimed?: (result: ExternalFadadaClaimOut) => void;
}) {
  const [form] = Form.useForm();
  const [searchKeyword, setSearchKeyword] = useState('');
  const claimMut = useMutation();

  const loadPeople = useCallback(
    (signal: AbortSignal) =>
      contractDispatchApi.resolvePeople({ query: searchKeyword, page: 1, limit: 50 }, signal),
    [searchKeyword],
  );
  const peopleState = useResource(loadPeople, {
    preserveDataOnReload: true,
    refreshOnPermissionsChanged: true,
  });
  const peopleOptions: ResolvedBatchPerson[] = peopleState.data?.matched ?? [];

  async function handleSubmit() {
    const values = await form.validateFields();
    const startsOn = values.starts_on as Dayjs | undefined;
    const endsOn = values.ends_on as Dayjs | undefined;
    await claimMut.run(
      () =>
        contractDispatchApi.claimExternalFadada({
          person_id: Number(values.person_id),
          sign_task_id: String(values.sign_task_id || '').trim(),
          reason: String(values.reason || '').trim(),
          contract_type: String(values.contract_type || '劳动合同').trim(),
          starts_on: startsOn ? startsOn.format('YYYY-MM-DD') : null,
          ends_on: endsOn ? endsOn.format('YYYY-MM-DD') : null,
        }),
      res => {
        message.success(
          res.archived
            ? `已关联并自动归档法大大合同 #${res.contract_id}`
            : `已关联法大大合同 #${res.contract_id}，系统将自动持续同步签署结果`,
        );
        onClaimed?.(res);
        onClose();
      },
    );
  }

  return (
    <Modal
      open
      title="关联法大大已有合同"
      okText="确认关联"
      cancelText="取消"
      confirmLoading={claimMut.pending}
      onCancel={() => {
        if (!claimMut.pending) onClose();
      }}
      onOk={() => void handleSubmit()}
      width={560}
      destroyOnHidden
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <Alert
          type="info"
          showIcon
          title="关联前自动核对"
          description="系统将实时查询法大大签署任务详情，核验：① 任务归属企业与已启用签约主体一致；② 任务编号全局未重复绑定；③ 签署人姓名与手机号匹配目标员工。"
        />
        {peopleState.error && (
          <Alert type="error" showIcon title={peopleState.error.message} />
        )}
        {claimMut.error && <Alert type="error" showIcon title={claimMut.error.message} />}
        <Form
          form={form}
          layout="vertical"
          initialValues={{ contract_type: '劳动合同' }}
          disabled={claimMut.pending}
        >
          <Form.Item
            name="person_id"
            label="目标员工"
            rules={[{ required: true, message: '请选择目标员工' }]}
          >
            <Select
              showSearch
              filterOption={false}
              loading={peopleState.loading}
              placeholder="输入姓名或员工编号搜索"
              onSearch={val => setSearchKeyword(val)}
              options={peopleOptions.map(p => ({
                value: p.person_id,
                label: `${p.name}（${p.employee_no || '无工号'}${p.company_name ? ` / ${p.company_name}` : ''}）`,
              }))}
            />
          </Form.Item>
          <Form.Item
            name="sign_task_id"
            label="法大大签署编号"
            rules={[{ required: true, whitespace: true, message: '请输入法大大签署编号' }]}
          >
            <Input placeholder="例如 1700000000000000000" maxLength={128} />
          </Form.Item>
          <Form.Item name="contract_type" label="合同类型">
            <Input placeholder="默认 劳动合同" maxLength={64} />
          </Form.Item>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
            <Form.Item name="starts_on" label="合同开始日期（可选）">
              <DatePicker style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="ends_on" label="合同结束日期（可选）">
              <DatePicker style={{ width: '100%' }} />
            </Form.Item>
          </div>
          <Form.Item
            name="reason"
            label="关联说明"
            rules={[{ required: true, whitespace: true, message: '请填写关联说明' }]}
          >
            <Input.TextArea
              rows={3}
              maxLength={500}
              placeholder="例如：在法大大后台直接发起的合同，现补充关联到系统台账"
            />
          </Form.Item>
        </Form>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          若合同已在法大大签署完成，关联后将自动下载原件归档；若仍在签署中，系统将自动持续同步签署进度。
        </Typography.Text>
      </div>
    </Modal>
  );
}

export function ExternalFadadaClaimModal({
  open,
  onClose,
  onClaimed,
}: ExternalFadadaClaimModalProps) {
  if (!open) return null;
  return <ExternalFadadaClaimModalBody onClose={onClose} onClaimed={onClaimed} />;
}
