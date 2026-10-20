import { useCallback, useState } from "react";
import { Alert, Button, Checkbox, Form, Input, Modal, Space, Table } from "antd";
import { EntityListPage, FilterPanel, clickableRow } from "@mmos/ui";
import { api, type Capabilities, type Schema } from "./api";
import { EMPTY_CAPABILITIES, hasBusinessAccess } from "./permissions";
import { FieldInputs } from "./Fields";
import { type Field } from "./fieldDefinitions";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { enumLabel } from "../../shared/presentation/enumPresentation";
import { CodeValue } from "../../shared/presentation/DataValue";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";
import { AssignmentButton } from "./AssignmentButton";
import { canReadPersonDetail } from "../hr/permissions";

const personFields: Field[] = [
  { name: "employee_no", label: "员工编号", required: true, max: 64 },
  { name: "name", label: "姓名", required: true, max: 128 },
  { name: "status", label: "状态", kind: "status", required: true },
];
const customerFields: Field[] = [
  { name: "customer_name", label: "客户名称", required: true, max: 200 },
  { name: "status", label: "状态", kind: "status", required: true },
];
type MasterValues = Schema["CustomerInput"] & Schema["PersonInput"];
type Row = {
  id: number;
  values: Partial<MasterValues>;
  code: string;
  name: string;
  status: string;
  positionName?: string | null;
  departmentName?: string | null;
  companyName?: string | null;
  employmentStatus?: Schema["PersonOut"]["employment_status"];
  probationStatus?: Schema["PersonDetail"]["probation_status"];
  conversionDate?: string | null;
  prefix?: string | null;
};

const employmentStatusLabel = (value: Row["employmentStatus"]) =>
  value ? enumLabel("employment", value) : "待确认";

function MasterForm({
  kind,
  row,
  onSaved,
  onDenied,
  onCancel,
  category,
  canSetStatus,
}: {
  kind: "people" | "customers";
  row: Row | null;
  onSaved: () => void;
  onDenied: (error: Error) => void;
  onCancel: () => void;
  category: "data" | "status";
  canSetStatus: boolean;
}) {
  const mutation = useMutation(onDenied);
  const people = kind === "people";
  const form = (
    <Form
      layout="vertical"
      preserve={false}
      initialValues={row?.values ?? { status: "ACTIVE", requires_quotation_signing: false }}
      onFinish={(values: MasterValues) =>
        void mutation.run(async () => {
          if (people) {
            if (row) return api.updatePerson(row.id, category === "status" ? { status: values.status } : { employee_no: values.employee_no, name: values.name });
            return api.savePerson({ employee_no: values.employee_no, name: values.name, status: canSetStatus ? values.status : "ACTIVE" });
          }
          if (!row)
            return api.createCustomer({
              customer_name: values.customer_name,
              status: values.status,
              requires_quotation_signing: values.requires_quotation_signing ?? false,
            });
          return api.updateCustomer(row.id, {
            customer_name: values.customer_name,
            status: values.status,
            requires_quotation_signing: values.requires_quotation_signing ?? false,
          });
        }, onSaved)
      }
    >
      <Alert
        type="info"
        title={
          people
            ? "已关联账号的员工编号不可更改；此处维护内部人员基础资料。"
            : !row
              ? "客户编码和项目编号前缀将在创建时由系统自动生成。"
              : "客户编码和项目编号前缀创建后不可修改；可维护客户名称与状态。"
        }
      />
      {!people && row && (
        <>
          <Form.Item label="客户编码">
            <Input aria-label="客户编码" value={row.code} disabled />
          </Form.Item>
          <Form.Item label="项目编号前缀">
            <Input aria-label="项目编号前缀" value={row.prefix ?? "—"} disabled />
          </Form.Item>
        </>
      )}
      {people && row && <Form.Item label="当前职位"><Input aria-label="当前职位" value={row.positionName ?? "未分配"} disabled /></Form.Item>}
      {people && row && <Form.Item label="在职状态"><Input aria-label="在职状态" value={employmentStatusLabel(row.employmentStatus)} disabled /></Form.Item>}
      <FieldInputs fields={people ? row ? category === "status" ? personFields.slice(2) : personFields.slice(0, 2) : canSetStatus ? personFields : personFields.slice(0, 2) : customerFields} />
      {!people && <Form.Item name="requires_quotation_signing" valuePropName="checked" extra="启用后，待审核报价通过前须填写确认结果、北京时间及真实签单附件；不修改历史已通过报价。"><Checkbox>报价通过前必须完成签单确认</Checkbox></Form.Item>}
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Space>
        <Button type="primary" htmlType="submit" loading={mutation.pending}>
          {people ? "保存人员" : "保存客户"}
        </Button>
        <Button disabled={mutation.pending} onClick={onCancel}>
          {people && row ? "取消编辑" : "取消"}
        </Button>
      </Space>
    </Form>
  );
  return (
    <Modal
      title={row ? (people ? category === "status" ? "启停人员" : "编辑人员" : "管理客户") : (people ? "新建人员" : "新建客户")}
      open
      footer={null}
      destroyOnHidden
      closable={!mutation.pending}
      keyboard={!mutation.pending}
      mask={{ closable: false }}
      onCancel={() => {
        if (!mutation.pending) onCancel();
      }}
    >
      {form}
    </Modal>
  );
}
export function MasterDataPage({ kind, capabilities = EMPTY_CAPABILITIES, manageAssignments = false, manageDirectorySync = false, navigate }: { kind: "people" | "customers"; capabilities?: Capabilities; manageAssignments?: boolean; manageDirectorySync?: boolean; navigate?: (path: string) => void }) {
  const [search, setSearch] = useState(() => kind === "people" ? new URLSearchParams(window.location.search).get("search") ?? "" : "");
  const [page, setPage] = useState(1);
  const loader = useCallback(
    async (signal: AbortSignal) => {
      const query = { search, offset: (page - 1) * 20, limit: 20 };
      if (kind === "people") {
        const data = await api.people(query, signal);
        return {
          count: data.count,
          items: data.items.map((row) => ({
            id: row.person_id,
            values: {
              employee_no: row.employee_no ?? "",
              name: row.name,
              status: row.status as "ACTIVE" | "INACTIVE",
            },
            code: row.employee_no ?? "—",
            name: row.name,
            status: row.status,
            positionName: row.position_name,
            departmentName: row.current_department?.name,
            companyName: row.current_company?.name,
            employmentStatus: row.employment_status,
            probationStatus: row.probation_status,
            conversionDate: row.conversion_date,
          })),
        };
      }
      const data = await api.customers(query, signal);
      return {
        count: data.count,
        items: data.items.map((row) => ({
          id: row.customer_id,
          values: {
            customer_name: row.customer_name,
            requires_quotation_signing: row.requires_quotation_signing ?? false,
            status: row.status as "ACTIVE" | "INACTIVE",
          },
          code: row.customer_code,
          name: row.customer_name,
          status: row.status,
          prefix: row.project_prefix,
        })),
      };
    },
    [kind, search, page],
  );
  const state = useResource<{ count: number; items: Row[] }>(loader, { refreshOnPermissionsChanged: true });
  if (!state.data)
    return (
      <EntityListPage title={kind === "people" ? "人员主库" : "客户管理"}>
        <ResourceState error={state.error} reload={state.reload} />
      </EntityListPage>
    );
  return (
    <LoadedMasterDataPage
      kind={kind}
      capabilities={capabilities}
      navigate={navigate}
      manageAssignments={manageAssignments}
      manageDirectorySync={manageDirectorySync}
      search={search}
      page={page}
      state={{ data: state.data, reload: state.reload, deny: state.deny }}
      onSearch={(value) => {
        setSearch(value);
        setPage(1);
        state.reload();
      }}
      onPageChange={(value) => {
        setPage(value);
        state.reload();
      }}
    />
  );
}

// The editable copy belongs to the current successful read. Loading or denial
// unmounts this component, discarding the copy and any pending form callbacks.
function LoadedMasterDataPage({
  kind,
  capabilities,
  navigate,
  manageAssignments,
  manageDirectorySync,
  search,
  page,
  state,
  onSearch,
  onPageChange,
}: {
  kind: "people" | "customers";
  capabilities: Capabilities;
  navigate?: (path: string) => void;
  manageAssignments: boolean;
  manageDirectorySync: boolean;
  search: string;
  page: number;
  state: {
    data: { count: number; items: Row[] };
    reload: () => void;
    deny: (error: Error) => void;
  };
  onSearch: (value: string) => void;
  onPageChange: (value: number) => void;
}) {
  const [edit, setEdit] = useState<Row | null | undefined>();
  const [category, setCategory] = useState<"data" | "status">("data");
  const title = kind === "people" ? "人员" : "客户";
  const can = (code: string) => hasBusinessAccess(capabilities, `hr.${code}`);
  const editorAllowed = kind === "customers" || edit === undefined || can(edit === null
    ? "create_person" : category === "status" ? "set_person_status" : "edit_person");
  if (edit !== undefined && !editorAllowed) setEdit(undefined);
  const canHistory = can("view_assignment_history");
  const canAssignment = can("change_primary_assignment") || (capabilities.permissions_mode === "LEGACY" && manageAssignments);
  return (
    <EntityListPage
      title={kind === "people" ? "人员主库" : "客户管理"}
      actions={<Space>
        {(kind === "customers" || can("create_person")) && <Button type="primary" onClick={() => { setCategory("data"); setEdit(null); }}>
          新建{title}
        </Button>}
        {kind === "people" && manageDirectorySync && <Button href="/directory-sync">飞书同步中心</Button>}
      </Space>}
    >
      {edit !== undefined && editorAllowed && (
        <MasterForm
          key={edit?.id ?? "new"}
          kind={kind}
          row={edit}
          category={category}
          canSetStatus={can("set_person_status")}
          onSaved={() => {
            setEdit(undefined);
            state.reload();
          }}
          onDenied={(error) => {
            setEdit(undefined);
            state.deny(error);
          }}
          onCancel={() => setEdit(undefined)}
        />
      )}
      <FilterPanel>
        <Input.Search
          aria-label={`搜索${title}`}
          placeholder={`搜索${title}编号或名称`}
          defaultValue={search}
          onSearch={onSearch}
        />

      </FilterPanel>
      <Table<Row>
        bordered
        onRow={kind === 'people' && navigate && canReadPersonDetail(capabilities) ? row => clickableRow(() => navigate(`/people/${row.id}`)) : undefined}
        rowKey="id"
        dataSource={state.data.items}
        scroll={{ x: 650 }}
        locale={{ emptyText: `暂无${title}` }}
        pagination={{
          current: page,
          pageSize: 20,
          total: state.data.count,
          showSizeChanger: false,
          onChange: onPageChange,
        }}
        columns={[
          ...(kind === "customers" ? [{ title: "客户 ID", dataIndex: "id" }] : []),
          { title: kind === "people" ? "工号" : "编号", dataIndex: "code", render: (value: string) => <CodeValue value={value} /> },
          {
            title: kind === "people" ? "姓名" : "客户名称",
            dataIndex: "name",
          },
          ...(kind === "people"
            ? [
                { title: "部门", dataIndex: "departmentName", render: (value: string | null | undefined) => value ?? "未分配" },
                { title: "公司", dataIndex: "companyName", render: (value: string | null | undefined) => value ?? "未确认" },
                { title: "试用阶段", dataIndex: "probationStatus", render: (value: Row["probationStatus"]) => <EnumTag domain="probation" value={value ?? 'UNKNOWN'} /> },
                { title: "转正日期", dataIndex: "conversionDate", render: (value: string | null | undefined) => value ?? '—' },
                { title: "公司职位", dataIndex: "positionName", render: (value: string | null | undefined) => value ?? "未分配" },
                { title: "在职状态", dataIndex: "employmentStatus", render: (value: Row["employmentStatus"]) => value ? <EnumTag domain="employment" value={value} /> : "待确认" },
              ]
            : []),
          ...(kind === "customers"
            ? [{ title: "项目编号前缀", dataIndex: "prefix", render: (value: string | null) => <CodeValue value={value} /> }]
            : []),
          { title: kind === 'people' ? '档案状态' : '状态', dataIndex: "status", render: (value: string) => <EnumTag domain={kind === "people" ? "person" : "customer"} value={value} /> },
          {
            title: "操作",
            render: (_, row) => (
              <Space>{(kind === "customers" || can("edit_person")) && <Button onClick={() => { setCategory("data"); setEdit(row); }}>{kind === "customers" ? "管理客户" : "编辑人员"}</Button>}
                {kind === "people" && can("set_person_status") && <Button onClick={() => { setCategory("status"); setEdit(row); }}>启停人员</Button>}
                {kind === "people" && (canHistory || canAssignment) && <AssignmentButton person={row} canHistory={canHistory} canChange={canAssignment} onChanged={state.reload} onDenied={state.deny} />}
              </Space>
            ),
          },
        ]}
      />
    </EntityListPage>
  );
}
