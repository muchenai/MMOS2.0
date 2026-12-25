import { useCallback, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Empty,
  Descriptions,
  Drawer,
  Form,
  Input,
  InputNumber,
  Pagination,
  Radio,
  Select,
  Table,
  Tag,
  Typography,
  message,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import type { BatchDispatchSeedPerson } from './ContractBatchDispatchModal';
import { contractScenariosApi, type PartTimeException } from './contractScenariosApi';

const STATUS_META: Record<string, { label: string; color: string }> = {
  PENDING_HR_REVIEW: { label: '待人事审核', color: 'gold' },
  PENDING: { label: '待审核', color: 'gold' },
  APPROVED: { label: '已批准待发单', color: 'blue' },
  REJECTED: { label: '已驳回', color: 'red' },
  DISPATCHED: { label: '已发起签约', color: 'green' },
};

const STATUS_FILTER_OPTIONS = [
  { value: 'PENDING_HR_REVIEW', label: STATUS_META.PENDING_HR_REVIEW.label },
  { value: 'APPROVED', label: STATUS_META.APPROVED.label },
  { value: 'REJECTED', label: STATUS_META.REJECTED.label },
  { value: 'DISPATCHED', label: STATUS_META.DISPATCHED.label },
];

const PAY_UNIT_LABELS: Record<string, string> = {
  DAILY: '每日',
  PER_DAY: '每日',
  HOURLY: '每小时',
  PER_HOUR: '每小时',
  MONTHLY: '每月',
  PER_MONTH: '每月',
};

function normalizePayUnit(unit: string | null | undefined): 'DAILY' | 'HOURLY' | 'MONTHLY' {
  const normalized = (unit || '').trim().toUpperCase();
  if (normalized === 'HOURLY' || normalized === 'PER_HOUR') return 'HOURLY';
  if (normalized === 'MONTHLY' || normalized === 'PER_MONTH') return 'MONTHLY';
  return 'DAILY';
}

export interface ContractPartTimeExceptionsTabProps {
  canDispatch: boolean;
  onDispatchException: (seed: BatchDispatchSeedPerson) => void;
}

interface ReviewFormValues {
  decision: 'APPROVE' | 'REJECT';
  company_id?: number;
  signer_name?: string;
  signer_mobile?: string;
  signer_id_number?: string;
  signer_address?: string;
  pay_unit?: 'DAILY' | 'HOURLY' | 'MONTHLY';
  salary_amount?: number | null;
  review_note?: string;
}

export function ContractPartTimeExceptionsTab({
  canDispatch,
  onDispatchException,
}: ContractPartTimeExceptionsTabProps) {
  const [statusFilter, setStatusFilter] = useState<string | undefined>(undefined);
  const [page, setPage] = useState(1);
  const pageSize = 20;

  const [reviewing, setReviewing] = useState<PartTimeException | null>(null);
  const [form] = Form.useForm<ReviewFormValues>();
  const decision = Form.useWatch('decision', form);
  const reviewMut = useMutation();

  const loadList = useCallback(
    (signal: AbortSignal) =>
      contractScenariosApi.listPartTimeExceptions(
        { status: statusFilter, offset: (page - 1) * pageSize, limit: pageSize },
        signal,
      ),
    [statusFilter, page],
  );
  const listState = useResource(loadList, { refreshOnPermissionsChanged: true });

  const loadOptions = useCallback(
    (signal: AbortSignal) => contractScenariosApi.options(signal),
    [],
  );
  const optionsState = useResource(loadOptions, { refreshOnPermissionsChanged: true });

  function closeDrawer() {
    if (reviewMut.pending) return;
    form.resetFields();
    reviewMut.reset();
    setReviewing(null);
  }

  function openReview(row: PartTimeException) {
    form.resetFields();
    reviewMut.reset();
    setReviewing(row);
    form.setFieldsValue({
      decision: 'APPROVE',
      company_id: row.company_id ?? undefined,
      signer_name: row.signer_name,
      signer_mobile: '',
      signer_id_number: '',
      signer_address: row.signer_address || '',
      pay_unit: normalizePayUnit(row.pay_unit),
      salary_amount: row.salary_amount ? Number(row.salary_amount) : undefined,
      review_note: row.review_note || '',
    });
  }

  async function handleReview(values: ReviewFormValues) {
    if (!reviewing) return;
    const payload =
      values.decision === 'REJECT'
        ? {
            decision: 'REJECT' as const,
            review_note: values.review_note ?? '',
          }
        : {
            decision: 'APPROVE' as const,
            company_id: values.company_id ?? null,
            signer_name: values.signer_name,
            signer_mobile: values.signer_mobile?.trim() || undefined,
            signer_id_number: values.signer_id_number?.trim() || undefined,
            signer_address: values.signer_address,
            pay_unit: values.pay_unit,
            salary_amount: values.salary_amount ?? null,
            review_note: values.review_note ?? '',
          };
    await reviewMut.run(
      () => contractScenariosApi.reviewPartTimeException(reviewing.id, payload),
      () => {
        message.success(
          values.decision === 'APPROVE' ? '已批准该兼职签约申请' : '已驳回该兼职签约申请',
        );
        form.resetFields();
        reviewMut.reset();
        setReviewing(null);
        listState.reload();
      },
    );
  }

  const columns: ColumnsType<PartTimeException> = [
    { title: '提报项目', dataIndex: 'project_name', width: 170, ellipsis: true },
    { title: '兼职姓名', dataIndex: 'signer_name', width: 110 },
    {
      title: '外部人员编号',
      dataIndex: 'external_subject_code',
      width: 130,
      render: v => v || <Typography.Text type="secondary">填表提报</Typography.Text>,
    },
    {
      title: '身份核验',
      width: 140,
      render: (_, row) =>
        row.has_verified_identity ? (
          <Tag color="green">已核验 ({row.signer_mobile_masked})</Tag>
        ) : (
          <Tag color="warning">待补齐证件/手机</Tag>
        ),
    },
    { title: '签约公司', dataIndex: 'company_name', width: 170, render: v => v || '待人事指定' },
    {
      title: '报酬标准',
      width: 130,
      render: (_, row) => {
        const unitLabel = PAY_UNIT_LABELS[row.pay_unit] ?? '按约定';
        return row.salary_amount ? `${unitLabel} ¥${row.salary_amount}` : unitLabel;
      },
    },
    { title: '提报原因', dataIndex: 'reason', width: 200, ellipsis: true },
    { title: '提报人', dataIndex: 'submitted_by_name', width: 100 },
    {
      title: '状态',
      dataIndex: 'status',
      width: 120,
      render: (st: string) => {
        const meta = STATUS_META[st] ?? { label: '状态待识别', color: 'default' };
        return <Tag color={meta.color}>{meta.label}</Tag>;
      },
    },
    {
      title: '操作',
      fixed: 'right',
      width: 180,
      render: (_, row) => (
        <div style={{ display: 'inline-flex', gap: 6, whiteSpace: 'nowrap' }}>
          {canDispatch && row.status !== 'DISPATCHED' && (
            <Button type="link" size="small" style={{ padding: 0 }} onClick={() => openReview(row)}>
              审核核实
            </Button>
          )}
          {canDispatch && row.status === 'APPROVED' && (
            <Button
              type="link"
              size="small"
              style={{ padding: 0 }}
              onClick={() =>
                onDispatchException({
                  itemKey: `pt-exc-${row.id}`,
                  partTimeExceptionRequestId: row.id,
                  companyId: row.company_id ?? null,
                  name: row.signer_name,
                  employeeNo: row.external_subject_code || '',
                  scene: 'ONBOARDING',
                })
              }
            >
              发起兼职协议
            </Button>
          )}
        </div>
      ),
    },
  ];

  const companies = (optionsState.data?.companies ?? []) as Array<{ id: number; name: string }>;

  return (
    <div
      style={{
        display: 'grid',
        gridTemplateColumns: 'minmax(0, 1fr)',
        gap: 12,
        width: '100%',
        maxWidth: '100%',
        minWidth: 0,
      }}
    >
      <Alert
        type="info"
        showIcon
        title="兼职签约审批说明"
        description="外部兼职默认不自动发送合同；由项目经理提交签约申请、人事核实身份与签约公司并审批通过后，再发起兼职协议签署。"
      />

      <Card
        size="small"
        style={{ width: '100%', maxWidth: '100%', minWidth: 0 }}
        styles={{ body: { minWidth: 0, maxWidth: '100%' } }}
      >
        <div
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            gap: 8,
            alignItems: 'center',
            justifyContent: 'space-between',
            width: '100%',
            maxWidth: '100%',
            minWidth: 0,
            marginBottom: 12,
          }}
        >
          <Select
            aria-label="筛选兼职签约状态"
            placeholder="提报状态"
            allowClear
            style={{ width: 160 }}
            value={statusFilter}
            onChange={v => {
              setPage(1);
              setStatusFilter(v);
            }}
            options={STATUS_FILTER_OPTIONS}
          />
          <Button onClick={() => listState.reload()}>刷新</Button>
        </div>

        {listState.error ? (
          <ResourceState error={listState.error} reload={listState.reload} />
        ) : (
          <>
            <Table<PartTimeException>
              rowKey="id"
              size="small"
              bordered
              loading={listState.loading}
              dataSource={listState.data?.items ?? []}
              columns={columns}
              scroll={{ x: 'max-content' }}
              pagination={false}
              locale={{
                emptyText: (
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无兼职合同审批记录" />
                ),
              }}
            />
            <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 12 }}>
              <Pagination
                current={page}
                pageSize={pageSize}
                total={listState.data?.total ?? 0}
                showSizeChanger={false}
                onChange={setPage}
              />
            </div>
          </>
        )}
      </Card>

      <Drawer
        open={Boolean(reviewing)}
        title={reviewing ? `审批兼职签约申请：${reviewing.signer_name}` : '审批兼职签约申请'}
        size={520}
        onClose={closeDrawer}
        destroyOnHidden
        extra={
          <Button type="primary" loading={reviewMut.pending} onClick={() => form.submit()}>
            提交审核结果
          </Button>
        }
      >
        {reviewMut.error && (
          <Alert
            type="error"
            showIcon
            title={reviewMut.error.message}
            style={{ marginBottom: 12 }}
          />
        )}
        {reviewing && (
          <Descriptions
            size="small"
            bordered
            column={1}
            style={{ marginBottom: 12 }}
          >
            <Descriptions.Item label="已留存脱敏手机号">
              {reviewing.signer_mobile_masked || '暂未留存，请审核补齐'}
            </Descriptions.Item>
            <Descriptions.Item label="已留存脱敏身份证号">
              {reviewing.signer_id_masked || '暂未留存，请审核补齐'}
            </Descriptions.Item>
          </Descriptions>
        )}
        <Form form={form} layout="vertical" disabled={reviewMut.pending} onFinish={handleReview}>
          <Form.Item label="审核决定" name="decision" rules={[{ required: true }]}>
            <Radio.Group
              options={[
                { value: 'APPROVE', label: '核实通过并批准' },
                { value: 'REJECT', label: '驳回提报' },
              ]}
            />
          </Form.Item>
          {decision === 'APPROVE' && (
            <>
              <Form.Item
                label="签约公司（必填）"
                name="company_id"
                rules={[{ required: true, message: '请选择签约公司' }]}
              >
                <Select
                  placeholder="请选择签约公司"
                  options={companies.map(c => ({ value: c.id, label: c.name }))}
                />
              </Form.Item>
              <Form.Item label="签署人姓名" name="signer_name" rules={[{ required: true }]}>
                <Input />
              </Form.Item>
              <Form.Item
                label="签署人手机号"
                name="signer_mobile"
                extra={
                  reviewing?.signer_mobile_masked
                    ? `当前已加密留存：${reviewing.signer_mobile_masked}（无需变更可留空）`
                    : '尚未留存手机号，批准前请补齐 11 位手机号'
                }
              >
                <Input placeholder="输入新手机号或留空沿用已留存号码" />
              </Form.Item>
              <Form.Item
                label="签署人身份证号"
                name="signer_id_number"
                extra={
                  reviewing?.signer_id_masked
                    ? `当前已加密留存：${reviewing.signer_id_masked}（无需变更可留空）`
                    : '尚未留存身份证号，批准前请补齐证件号'
                }
              >
                <Input placeholder="输入新身份证号或留空沿用已留存证件号" />
              </Form.Item>
              <Form.Item label="通讯地址" name="signer_address">
                <Input />
              </Form.Item>
              <Form.Item label="计薪方式" name="pay_unit">
                <Select
                  options={[
                    { value: 'DAILY', label: '日薪' },
                    { value: 'HOURLY', label: '时薪' },
                    { value: 'MONTHLY', label: '月薪' },
                  ]}
                />
              </Form.Item>
              <Form.Item label="报酬金额" name="salary_amount">
                <InputNumber min={1} precision={2} style={{ width: '100%' }} />
              </Form.Item>
            </>
          )}
          <Form.Item
            label="审核说明"
            name="review_note"
            rules={
              decision === 'REJECT'
                ? [{ required: true, whitespace: true, message: '驳回时必须填写驳回原因' }]
                : undefined
            }
          >
            <Input.TextArea rows={3} maxLength={500} placeholder="填写核实说明或驳回原因" />
          </Form.Item>
        </Form>
      </Drawer>
    </div>
  );
}
