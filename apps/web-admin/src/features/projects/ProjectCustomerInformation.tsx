import { useCallback, useState } from "react";
import { Alert, Button, Descriptions, Form, Modal, Space, Table } from "antd";
import type { Schema } from "./api";
import { customerContactsApi } from "./customerContactsApi";
import { CustomerContactFields } from "./CustomerContactFields";
import { ProjectCompanyEditor } from "./ProjectCompanyEditor";
import {
  contactNames,
  customerContactRoles,
  customerTypeLabel,
  companyLabel,
} from "./customerContactDefinitions";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";
import { formatDateTime } from "../../shared/presentation/dateTime";

export function CustomerInformationSummary({
  value,
}: {
  value: Record<string, unknown>;
}) {
  return (
    <Descriptions
      size="small"
      bordered
      column={1}
      items={[
        { key: "company", label: "公司主体", children: companyLabel(value.company_snapshot) },
        {
          key: "type",
          label: "客户类型",
          children: customerTypeLabel(value.customer_type),
        },
        ...customerContactRoles.map(({ role, label }) => ({
          key: role,
          label,
          children: contactNames(value[role]),
        })),
      ]}
    />
  );
}

export function ProjectCustomerInformation({
  projectId,
  customerId,
  onChanged,
  variant,
}: {
  projectId: number;
  customerId: number;
  onChanged?: () => void;
  variant?: "signing";
}) {
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        customerContactsApi.information(projectId, signal),
      [projectId],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const [editing, setEditing] = useState(false);
  const [companyEditing, setCompanyEditing] = useState(false);
  const [history, setHistory] = useState(false);
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  const information = state.data;
  const actions = <>
    {state.data.can_edit && <Button onClick={() => setEditing(true)}>配置项目客户信息</Button>}
    {state.data.can_change_company && <Button onClick={() => setCompanyEditing(true)}>补填或更正公司主体</Button>}
    <Button onClick={() => setHistory(true)}>客户信息变更历史</Button>
  </>;
  const content = (
    <>
      {variant === "signing" ? <header className="pd-signing-header">
        <h3>项目客户信息</h3>
        <div className="pd-signing-actions">{actions}</div>
      </header> : <Space><h3>项目客户信息</h3>{actions}</Space>}
      {variant === "signing" ? <dl className="pd-customer-facts">
        <div className="pd-customer-identity">
          <dt>公司主体</dt>
          <dd>{companyLabel(state.data.company_snapshot)}</dd>
        </div>
        <div className="pd-customer-identity">
          <dt>客户类型</dt>
          <dd>{customerTypeLabel(state.data.customer_type)}</dd>
        </div>
        {customerContactRoles.map(({ role, label }) => (
          <div key={role}>
            <dt>{label}</dt>
            <dd>{contactNames(information[role])}</dd>
          </div>
        ))}
      </dl> : <CustomerInformationSummary value={state.data} />}
      <Modal title="补填或更正公司主体" open={companyEditing && state.data.can_change_company} onCancel={() => setCompanyEditing(false)} footer={null} destroyOnHidden width={640}>
        {companyEditing && <ProjectCompanyEditor projectId={projectId} customerId={customerId} onDenied={state.deny} onCancel={() => setCompanyEditing(false)} onSaved={() => { setCompanyEditing(false); state.reload(); onChanged?.(); }} />}
      </Modal>
      <Modal
        title="配置项目客户信息"
        open={editing && state.data.can_edit}
        footer={null}
        destroyOnHidden
        onCancel={() => setEditing(false)}
      >
        <InformationEditor
          value={state.data}
          customerId={customerId}
          onDenied={state.deny}
          onCancel={() => setEditing(false)}
          onSaved={() => {
            setEditing(false);
            state.reload();
            onChanged?.();
          }}
        />
      </Modal>
      <Modal
        title="客户信息变更历史"
        open={history}
        footer={null}
        destroyOnHidden
        width={900}
        onCancel={() => setHistory(false)}
      >
        {history && <InformationHistory projectId={projectId} />}
      </Modal>
    </>
  );
  return variant === "signing"
    ? <section className="pd-signing-panel" aria-label="项目客户信息">{content}</section>
    : <Space orientation="vertical" style={{ width: "100%", marginBottom: 24 }}>{content}</Space>;
}
function InformationEditor({
  value,
  customerId,
  onDenied,
  onCancel,
  onSaved,
}: {
  value: Schema["ProjectCustomerInformation"];
  customerId: number;
  onDenied: (error: Error) => void;
  onCancel?: () => void;
  onSaved: () => void;
}) {
  const mutation = useMutation(onDenied);
  return (
    <Form
      layout="vertical"
      initialValues={value}
      disabled={mutation.pending}
      onFinish={(fields: Schema["ProjectCustomerUpdate"]) =>
        void mutation.run(
          () =>
            customerContactsApi.saveInformation(value.project_id, {
              ...fields,
              customer_type: fields.customer_type || null,
              customer_poc_ids: fields.customer_poc_ids ?? [],
              customer_pm_ids: fields.customer_pm_ids ?? [],
              resource_bp_ids: fields.resource_bp_ids ?? [],
              version: value.version,
            }),
          onSaved,
        )
      }
    >
      <CustomerContactFields
        snapshot={value}
        customerId={customerId}
        projectId={value.project_id}
        disabled={mutation.pending}
      />
      {mutation.error && <Alert type="error" title={mutation.error.message} style={{ marginBottom: 16 }} />}
      <Space>
        <Button htmlType="submit" type="primary" loading={mutation.pending}>
          保存客户信息
        </Button>
        {onCancel && (
          <Button disabled={mutation.pending} onClick={onCancel}>
            取消
          </Button>
        )}
      </Space>
    </Form>
  );
}
function InformationHistory({ projectId }: { projectId: number }) {
  const [page, setPage] = useState(1);
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        customerContactsApi.informationHistory(
          projectId,
          (page - 1) * 20,
          signal,
        ),
      [projectId, page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  if (!state.data)
    return <ResourceState error={state.error} reload={state.reload} />;
  return (
    <Table
      rowKey="id"
      dataSource={state.data.items}
      pagination={{
        current: page,
        pageSize: 20,
        total: state.data.count,
        showSizeChanger: false,
        onChange: setPage,
      }}
      columns={[
        {
          title: "时间",
          dataIndex: "created_at",
          render: (value: string) => formatDateTime(value),
        },
        { title: "操作人", dataIndex: "actor_name" },
        {
          title: "变更前",
          dataIndex: "before",
          render: (value: Record<string, unknown>) => (
            <CustomerInformationSummary value={value} />
          ),
        },
        {
          title: "变更后",
          dataIndex: "after",
          render: (value: Record<string, unknown>) => (
            <CustomerInformationSummary value={value} />
          ),
        },
      ]}
    />
  );
}
