import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Form, Input, Select, Space } from "antd";
import { customerContactsApi } from "./customerContactsApi";
import { useResource } from "./useResource";
import { CompanySelect } from "./CompanySelect";

import {
  contactNames,
  customerContactRoles,
  customerTypeLabel,
  companyLabel,
} from "./customerContactDefinitions";

export function CustomerContactFields({
  snapshot,
  applicationId,
  projectId,
  customerId,
  editable = true,
  disabled = false,
}: {
  snapshot: Record<string, unknown>;
  applicationId?: number;
  projectId?: number;
  customerId?: number;
  editable?: boolean;
  disabled?: boolean;
}) {
  const form = Form.useFormInstance();
  const watchedCustomer: unknown = Form.useWatch("customer_id", form);
  const watchedCompany: unknown = Form.useWatch("company_id", form);
  const selectedCustomer: unknown = watchedCustomer === undefined ? form.getFieldValue("customer_id") : watchedCustomer;
  const selectedCompany: unknown = watchedCompany === undefined ? form.getFieldValue("company_id") : watchedCompany;
  const currentCompany = projectId
    ? typeof snapshot.company_id === "number" ? snapshot.company_id : undefined
    : typeof selectedCompany === "number" ? selectedCompany : undefined;
  const currentCustomer = projectId
    ? customerId
    : typeof selectedCustomer === "number"
      ? selectedCustomer
      : customerId;
  const previousCustomer = useRef(currentCustomer);
  useEffect(() => {
    if (
      previousCustomer.current !== currentCustomer &&
      previousCustomer.current !== undefined
    ) {
      form.setFieldsValue(
        { company_id: null, ...Object.fromEntries(customerContactRoles.map(({ name }) => [name, []])) },
      );
    }
    previousCustomer.current = currentCustomer;
  }, [currentCustomer, form]);
  const previousCompany = useRef(currentCompany);
  useEffect(() => {
    if (previousCompany.current !== currentCompany) {
      form.setFieldsValue(Object.fromEntries(customerContactRoles.map(({ name }) => [name, []])));
    }
    previousCompany.current = currentCompany;
  }, [currentCompany, form]);
  return (
    <>
      <Form.Item
        name={editable && !projectId ? "company_id" : undefined}
        label="公司主体"
        extra={editable && !projectId ? "需先选择公司主体后，才可维护客户 POC、客户 PM 与资源 BP" : undefined}
      >
        {editable && !projectId ? <CompanySelect key={currentCustomer} customerId={currentCustomer} applicationId={applicationId} forApplication disabled={disabled} initialLabel={companyLabel(snapshot.company_snapshot)} />
          : <Input readOnly value={companyLabel(snapshot.company_snapshot)} />}
      </Form.Item>
      <Form.Item name={editable ? "customer_type" : undefined} label="客户类型">
        {editable ? (
          <Select
            getPopupContainer={trigger => trigger.parentElement ?? document.body}
            allowClear
            options={[
              { value: "DIRECT", label: "直签" },
              { value: "RESELL", label: "转手" },
            ]}
            disabled={disabled}
            placeholder="选填"
          />
        ) : (
          <Input readOnly value={customerTypeLabel(snapshot.customer_type)} />
        )}
      </Form.Item>
      {customerContactRoles.map(({ name, role, label }) => {
        const canEditContact = Boolean(editable && currentCustomer && currentCompany);
        const displayNames = contactNames(snapshot[role]);
        const readonlyDisplay = displayNames === "—" ? "" : displayNames;
        return (
          <Form.Item key={name} name={canEditContact ? name : undefined} label={label}>
            {canEditContact ? (
              <ContactSelect
                key={`${currentCustomer}:${currentCompany}`}
                customerId={currentCustomer!}
                companyId={currentCompany!}
                applicationId={applicationId}
                projectId={projectId}
                snapshot={snapshot[role]}
                disabled={disabled}
              />
            ) : (
              <Input
                readOnly
                disabled
                value={editable ? readonlyDisplay : displayNames}
                placeholder={editable ? "需先选择公司主体后填写" : undefined}
              />
            )}
          </Form.Item>
        );
      })}
    </>
  );
}

function ContactSelect({
  id,
  customerId,
  companyId,
  applicationId,
  projectId,
  snapshot,
  disabled,
  value = [],
  onChange,
}: {
  id?: string;
  customerId: number;
  companyId: number;
  applicationId?: number;
  projectId?: number;
  snapshot: unknown;
  disabled: boolean;
  value?: number[];
  onChange?: (ids: number[]) => void;
}) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [labels, setLabels] = useState<Map<number, string>>(new Map());
  const state = useResource(
    useCallback(
      (signal: AbortSignal) =>
        customerContactsApi.options(
          customerId,
          {
            company_id: companyId,
            application_id: applicationId,
            project_id: projectId,
            search,
            offset: (page - 1) * 20,
            limit: 20,
          },
          signal,
        ),
      [customerId, companyId, applicationId, projectId, search, page],
    ),
    { refreshOnPermissionsChanged: true },
  );
  const choices = new Map<number, string>(labels);
  if (Array.isArray(snapshot))
    for (const person of snapshot)
      if (
        person &&
        typeof person.id === "number" &&
        typeof person.name === "string"
      )
        choices.set(person.id, person.name);
  for (const person of state.data?.items ?? [])
    choices.set(person.id, person.name);
  const visible = new Set([
    ...(state.data?.items ?? []).map((person) => person.id),
    ...value,
  ]);
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Select<number[]>
        getPopupContainer={trigger => trigger.parentElement ?? document.body}
        id={id}
        mode="multiple"
        style={{ width: "100%" }}
        allowClear
        disabled={disabled || Boolean(state.error)}
        loading={state.loading}
        value={value}
        placeholder="按姓名搜索，可选择多人"
        showSearch={{
          filterOption: false,
          onSearch: (next) => {
            setSearch(next);
            setPage(1);
          },
        }}
        options={[...visible].map((personId) => ({
          value: personId,
          label: choices.get(personId) ?? `联系人 #${personId}`,
        }))}
        onChange={(next) => {
          setLabels(choices);
          onChange?.([...new Set(next)]);
        }}
      />
      {state.data && (
        <Space>
          {page > 1 && (
            <Button onClick={() => setPage((current) => current - 1)}>
              上一页联系人
            </Button>
          )}
          {state.data.count > page * 20 && (
            <Button onClick={() => setPage((current) => current + 1)}>
              下一页联系人
            </Button>
          )}
        </Space>
      )}
      {state.error && (
        <Alert
          type="error"
          title={state.error.message}
          action={<Button onClick={state.reload}>重新加载</Button>}
        />
      )}
    </Space>
  );
}
