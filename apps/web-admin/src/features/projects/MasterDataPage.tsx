import { canEditField, editablePayload, type FieldAccessMap } from "../../shared/finance/fieldAccess";
import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Button, Checkbox, Form, Input, Modal, Select, Space, Table } from "antd";
import { EntityListPage, FilterPanel, clickableRow } from "@mmos/ui";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { api, type Capabilities, type Schema } from "./api";
import { EMPTY_CAPABILITIES, hasBusinessAccess } from "./permissions";
import { FieldInputs } from "./Fields";
import { type Field } from "./fieldDefinitions";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { enumLabel } from "../../shared/presentation/enumPresentation";
import { CodeValue } from "../../shared/presentation/DataValue";
import { ResourceState } from "./ResourceState";
import { useMutation } from "./useResource";
import { AssignmentButton } from "./AssignmentButton";
import { canReadPersonDetail } from "../hr/permissions";
import { canPreviewLinks, canReadLinks } from '../person-links/permissions';
import { LINK_ACCESS_LOST, personLinksApi, type LinkPerson, type LinkSchema } from '../person-links/api';
import { linkLabels, accessLabels } from '../person-links/presentation';
import { PersonLinkPreview } from '../person-links/PersonLinkPreview';
import { usePersonLinkResource } from '../person-links/hooks';
import { financePage, updateFinanceQuery, withFinanceReturnTo } from "../../shared/navigation/financeNavigation";

const personFields: Field[] = [
  { name: "employee_no", label: "员工编号", required: true, max: 64 },
  { name: "name", label: "姓名", required: true, max: 128 },
  { name: "status", label: "状态", kind: "status", required: true },
];
const customerFields: Field[] = [
  { name: "customer_name", label: "客户名称", required: true, max: 200 },
  { name: "customer_full_name", label: "客户全名", required: true, max: 200 },
  { name: "taxpayer_id", label: "纳税人识别号", required: true, max: 64 },
  { name: "status", label: "状态", kind: "status", required: true },
];
type MasterValues = Schema["CustomerInput"] & Schema["PersonInput"];
type Row = {
  fieldAccess?: FieldAccessMap;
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
  customerFullName?: string | null;
  taxpayerId?: string | null;
  invoiceProjectName?: string | null;
  taxClassificationCode?: string | null;
  paymentTermsDays?: number | null;
  version?: number;
  identity?: LinkPerson;
};

const employmentStatusLabel = (value: Row["employmentStatus"]) =>
  value ? enumLabel("employment", value) : "待确认";

function MasterForm({
  kind,
  row,
  onSaved,
  onDeleted,
  onDenied,
  onCancel,
  category,
  canSetStatus,
  canDelete,
  fieldAccess,
}: {
  kind: "people" | "customers";
  row: Row | null;
  onSaved: () => void;
  onDeleted: () => void;
  onDenied: (error: Error) => void;
  onCancel: () => void;
  category: "data" | "status";
  canSetStatus: boolean;
  canDelete: boolean;
  fieldAccess?: FieldAccessMap;
}) {
  const mutation = useMutation(onDenied);
  const createAttempt = useRef<{ content: string; key: string } | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const people = kind === "people";
  const [customerForm] = Form.useForm<MasterValues>();
  const form = (
    <Form
      form={customerForm}
      layout="vertical"
      preserve={false}
      initialValues={people ? row?.values ?? { status: "ACTIVE" } : editablePayload(fieldAccess, row?.values ?? { status: "ACTIVE", requires_quotation_signing: false })}
      onFinish={(values: MasterValues) =>
        !confirmDelete && void mutation.run(async () => {
          if (people) {
            if (row) return api.updatePerson(row.id, category === "status" ? { status: values.status } : { employee_no: values.employee_no, name: values.name });
            return api.savePerson({ employee_no: values.employee_no, name: values.name, status: canSetStatus ? values.status : "ACTIVE" });
          }
          if (!row) {
            const content = JSON.stringify(values);
            if (createAttempt.current?.content !== content) createAttempt.current = { content, key: createIdempotencyKey() };
            return api.createCustomer({
              ...editablePayload(fieldAccess, { status: values.status ?? undefined, requires_quotation_signing: values.requires_quotation_signing ?? undefined }),
              customer_name: values.customer_name ?? "", customer_full_name: values.customer_full_name ?? "", taxpayer_id: values.taxpayer_id ?? "",
              idempotency_key: createAttempt.current.key,
            });
          }
          const changed = Object.fromEntries(Object.entries(values).filter(([key]) => customerForm.isFieldTouched(key as keyof MasterValues)));
          return api.updateCustomer(row.id, { ...editablePayload(fieldAccess, changed), version: row.version! });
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
            <Input aria-label="客户编码" value={row.code ?? ""} disabled />
          </Form.Item>
          <Form.Item label="项目编号前缀">
            <Input aria-label="项目编号前缀" value={row.prefix ?? "—"} disabled />
          </Form.Item>
        </>
      )}
      {people && row && <Form.Item label="当前职位"><Input aria-label="当前职位" value={row.positionName ?? "未分配"} disabled /></Form.Item>}
      {people && row && <Form.Item label="在职状态"><Input aria-label="在职状态" value={employmentStatusLabel(row.employmentStatus)} disabled /></Form.Item>}
      <FieldInputs fields={people ? row ? category === "status" ? personFields.slice(2) : personFields.slice(0, 2) : canSetStatus ? personFields : personFields.slice(0, 2) : customerFields.filter(field => canEditField(fieldAccess, field.name)).filter(field => category === "status" ? field.name === "status" : field.name !== "status" || canSetStatus && row?.status !== "INACTIVE")} />
      {!people && category !== "status" && canEditField(fieldAccess, "requires_quotation_signing") && <Form.Item name="requires_quotation_signing" valuePropName="checked" extra="新项目立项时记录此要求，PMO 可在立项后填写签单资料；不影响报价和启动，也不改变已有项目。"><Checkbox>是否需要签单</Checkbox></Form.Item>}
      {mutation.error && !confirmDelete && <Alert type="error" title={mutation.error.message} />}
      <Space>
        {!people && row && canDelete && <Button danger disabled={mutation.pending || confirmDelete} onClick={() => setConfirmDelete(true)}>删除客户</Button>}
        <Button type="primary" htmlType="submit" disabled={mutation.pending || confirmDelete} loading={mutation.pending}>
          {people ? "保存人员" : "保存客户"}
        </Button>
        <Button disabled={mutation.pending} onClick={onCancel}>
          {people && row ? "取消编辑" : "取消"}
        </Button>
      </Space>
    </Form>
  );
  return (
    <>
    <Modal
      title={row ? (people ? category === "status" ? "启停人员" : "编辑人员" : category === "status" ? "启停客户" : "管理客户") : (people ? "新建人员" : "新建客户")}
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
    {confirmDelete && !people && row && <Modal
      title="确认删除客户"
      open
      okText="确认删除"
      cancelText="取消删除"
      okButtonProps={{ danger: true, disabled: mutation.pending }}
      cancelButtonProps={{ disabled: mutation.pending }}
      confirmLoading={mutation.pending}
      closable={!mutation.pending}
      keyboard={!mutation.pending}
      mask={{ closable: false }}
      onCancel={() => { if (!mutation.pending) setConfirmDelete(false); }}
      onOk={() => void mutation.run(() => api.deleteCustomer(row.id), onDeleted)}
    >
      <p>即将删除客户“{row.name}”（{row.code}）。</p>
      <p>删除后不可恢复。已有业务引用的客户无法删除，请改为停用。</p>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
    </Modal>}
    </>
  );
}
export function MasterDataPage({ kind, capabilities = EMPTY_CAPABILITIES, manageAssignments = false, manageDirectorySync = false, navigate }: { kind: "people" | "customers"; capabilities?: Capabilities; manageAssignments?: boolean; manageDirectorySync?: boolean; navigate?: (path: string) => void }) {
  const [search, setSearch] = useState(() => new URLSearchParams(window.location.search).get(kind === "people" ? "search" : "customer_search") ?? "");
  const [page, setPage] = useState(() => kind === "customers" ? financePage("customer_page") : 1);
  const [identityMode, setIdentityMode] = useState(() => new URLSearchParams(window.location.search).get('identity_links') === '1');
  const [linkFilters, setLinkFilters] = useState<Pick<LinkSchema['PersonLinkPeopleQuery'], 'login_state' | 'hr_state'>>({ login_state: '', hr_state: '' });
  const scopedMode = kind === 'people' && canReadLinks(capabilities) && identityMode;
  const canReadCustomers = hasBusinessAccess(capabilities, "annotation.view_customers");
  const basis = `${kind}:${search}:${page}:${scopedMode}:${linkFilters.login_state}:${linkFilters.hr_state}`;
  const loader = useCallback(
    async (signal: AbortSignal) => {
      const query = { search, offset: (page - 1) * 20, limit: 20 };
      if (kind === "people") {
        const identities = scopedMode ? await personLinksApi.people({ ...linkFilters, q: search, offset: query.offset, limit: 20 }, signal) : undefined;
        const data = identities ? { count: identities.count, items: identities.items.map(row => row.person) } : await api.people(query, signal);
        return {
          basis,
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
            identity: identities?.items.find(identity => identity.person_id === row.person_id),
          })),
        };
      }
      const data = canReadCustomers ? await api.customers(query, signal) : { count: 0, items: [] };
      return {
        basis,
        count: data.count,
        items: data.items.map((row) => ({
          id: row.customer_id,
          fieldAccess: row.field_access,
          values: {
            customer_name: row.customer_name ?? "无权限",
            customer_full_name: row.customer_full_name ?? undefined,
            taxpayer_id: row.taxpayer_id ?? undefined,
            requires_quotation_signing: row.requires_quotation_signing ?? false,
            status: row.status as "ACTIVE" | "INACTIVE",
          },
          code: row.customer_code ?? "—",
          name: row.customer_name ?? "无权限",
          status: row.status ?? "",
          prefix: row.project_prefix,
          customerFullName: row.customer_full_name,
          taxpayerId: row.taxpayer_id,
          invoiceProjectName: row.invoice_project_name,
          taxClassificationCode: row.tax_classification_code,
          paymentTermsDays: row.payment_terms_days,
          version: row.version,
        })),
      };
    },
    [kind, search, page, scopedMode, linkFilters, basis, canReadCustomers],
  );
  const state = usePersonLinkResource<{ basis: string; count: number; items: Row[] }>(loader, { refreshOnPermissionsChanged: true, preserveDataOnReload: true, notifyDenied: scopedMode });
  const deny = state.deny;
  useEffect(() => {
    if (!scopedMode) return;
    const revoke = (event: Event) => deny((event as CustomEvent<Error>).detail);
    window.addEventListener(LINK_ACCESS_LOST, revoke);
    return () => window.removeEventListener(LINK_ACCESS_LOST, revoke);
  }, [scopedMode, deny]);
  if (!state.data || state.data.basis !== basis)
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
      identityMode={scopedMode}
      linkFilters={linkFilters}
      onIdentityMode={value => { setIdentityMode(value); setPage(1); setLinkFilters({ login_state: '', hr_state: '' }); }}
      onLinkFilters={value => { setLinkFilters(value); setPage(1); }}
      search={search}
      page={page}
      state={{ data: state.data, reload: state.reload, deny: state.deny }}
      onSearch={(value) => {
        setSearch(value);
        setPage(1);
        if (kind === "customers") updateFinanceQuery({ customer_search: value, customer_page: undefined });
        state.reload();
      }}
      onPageChange={(value) => {
        setPage(value);
        if (kind === "customers") updateFinanceQuery({ customer_page: value === 1 ? undefined : value });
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
  identityMode,
  linkFilters,
  onIdentityMode,
  onLinkFilters,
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
  identityMode: boolean;
  linkFilters: Pick<LinkSchema['PersonLinkPeopleQuery'], 'login_state' | 'hr_state'>;
  onIdentityMode: (value: boolean) => void;
  onLinkFilters: (value: Pick<LinkSchema['PersonLinkPeopleQuery'], 'login_state' | 'hr_state'>) => void;
}) {
  const [edit, setEdit] = useState<Row | null | undefined>();
  const [category, setCategory] = useState<"data" | "status">("data");
  const [selected, setSelected] = useState<number[]>([]);
  const [preview, setPreview] = useState(false);
  const title = kind === "people" ? "人员" : "客户";
  const can = (code: string) => hasBusinessAccess(capabilities, `hr.${code}`);
  const customerCan = (code: string) => hasBusinessAccess(capabilities, `annotation.${code}`);
  const customerRead = customerCan("view_customers");
  const editorAllowed = edit === undefined || (kind === "customers"
    ? customerCan(edit === null ? "create_customer" : category === "status" ? "set_customer_status" : "edit_customer") && (edit === null || customerRead)
    : can(edit === null ? "create_person" : category === "status" ? "set_person_status" : "edit_person"));
  if (edit !== undefined && !editorAllowed) setEdit(undefined);
  const canHistory = can("view_assignment_history");
  const canAssignment = can("change_primary_assignment") || (capabilities.permissions_mode === "LEGACY" && manageAssignments);
  return (
    <EntityListPage
      title={kind === "people" ? "人员主库" : "客户管理"}
      actions={<Space>
        {(kind === "customers" ? customerCan("create_customer") : can("create_person")) && <Button type="primary" onClick={() => { setCategory("data"); setEdit(null); }}>
          新建{title}
        </Button>}
        {kind === "people" && manageDirectorySync && <Button href="/directory-sync">飞书同步中心</Button>}
        {kind === 'people' && canReadLinks(capabilities) && <Button onClick={() => onIdentityMode(!identityMode)}>{identityMode ? '返回完整人员列表' : '身份关联筛选与批量关联'}</Button>}
      </Space>}
    >
      {identityMode && <><Alert type="info" title="仅显示同时拥有人员和集成读取权限的人员；退出关联模式可返回原人员范围。" />{canPreviewLinks(capabilities) && <Space wrap><span>仅选择当前页人员，每批最多 100 人</span><Button type="primary" disabled={!selected.length || selected.length > 100} onClick={() => setPreview(true)}>预检已选人员（{selected.length}/100）</Button><Button disabled={!selected.length} onClick={() => setSelected([])}>清空选择</Button></Space>}</>}
      {identityMode && preview && <PersonLinkPreview personIds={selected} people={state.data.items.flatMap(row => row.identity && selected.includes(row.id) ? [row.identity] : [])} capabilities={capabilities} onClose={() => setPreview(false)} onApplied={state.reload} />}
      {edit !== undefined && editorAllowed && (
        <MasterForm
          key={edit?.id ?? "new"}
          kind={kind}
          fieldAccess={edit?.fieldAccess ?? capabilities.finance_fields?.customer}
          row={edit}
          category={category}
          canSetStatus={kind === "customers" ? customerCan("set_customer_status") : can("set_person_status")}
          canDelete={kind === "customers" && category !== "status" && customerCan("delete_customer")}
          onSaved={() => {
            setEdit(undefined);
            state.reload();
          }}
          onDeleted={() => {
            setEdit(undefined);
            if (page > 1 && state.data.items.length === 1) onPageChange(page - 1);
            else state.reload();
          }}
          onDenied={(error) => {
            setEdit(undefined);
            state.deny(error);
          }}
          onCancel={() => setEdit(undefined)}
        />
      )}
      {kind === "customers" && !customerRead ? <Alert type="info" title="可新增客户，当前未授权查看客户列表。" /> : <>
      <FilterPanel>
        <Input.Search
          aria-label={`搜索${title}`}
          placeholder={kind === "customers" ? "搜索客户编号、名称、全称或税号" : `搜索${title}编号或名称`}
          defaultValue={search}
          onSearch={onSearch}
        />
        {identityMode && (['login_state', 'hr_state'] as const).map(field => <Select key={field} aria-label={field === 'login_state' ? '通讯录关联状态' : '审批关联状态'} value={linkFilters[field]} onChange={value => onLinkFilters({ ...linkFilters, [field]: value })} style={{ minWidth: 160 }} options={[{ value: '', label: field === 'login_state' ? '全部通讯录关联状态' : '全部审批关联状态' }, ...Object.entries(linkLabels).map(([value, label]) => ({ value, label }))]} />)}

      </FilterPanel>
      <Table<Row>
        key={`${identityMode}:${search}:${page}:${linkFilters.login_state}:${linkFilters.hr_state}`}
        rowSelection={identityMode && canPreviewLinks(capabilities) ? { selectedRowKeys: selected, hideSelectAll: true, onChange: keys => setSelected(keys.map(Number)), getCheckboxProps: row => ({ disabled: !row.identity?.can_preview, 'aria-label': `选择人员 ${row.id}` }) } : undefined}
        bordered
        onRow={navigate && (kind === 'customers' || canReadPersonDetail(capabilities)) ? row => clickableRow(() => navigate(kind === 'customers' ? withFinanceReturnTo(`/finance/customers/${row.id}`) : `/people/${row.id}`)) : undefined}
        rowKey="id"
        dataSource={state.data.items}
        scroll={{ x: kind === "customers" ? 1500 : 650 }}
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
            render: (value: string, row: Row) => kind === "customers" && navigate ? <a href={withFinanceReturnTo(`/finance/customers/${row.id}`)} onClick={event => { if (event.button === 0 && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) { event.preventDefault(); navigate(withFinanceReturnTo(`/finance/customers/${row.id}`)); } }}>{value}</a> : value,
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
            ? [
                { title: "客户全名", dataIndex: "customerFullName", render: (value: string | null | undefined) => value?.trim() || "待补充" },
                { title: "纳税人识别号", dataIndex: "taxpayerId", render: (value: string | null | undefined) => value?.trim() || "待补充" },
                { title: "项目名称（开票）", dataIndex: "invoiceProjectName", render: (value: string | null | undefined) => value?.trim() || "待补充" },
                { title: "产品和服务编码", dataIndex: "taxClassificationCode", render: (value: string | null | undefined) => value?.trim() || "待补充" },
                { title: "账期", dataIndex: "paymentTermsDays", render: (value: number | null | undefined) => value == null ? "待补充" : `${value} 天` },
                { title: "项目编号前缀", dataIndex: "prefix", render: (value: string | null) => <CodeValue value={value} /> },
              ]
            : []),
          { title: kind === 'people' ? '档案状态' : '状态', dataIndex: "status", render: (value: string) => <EnumTag domain={kind === "people" ? "person" : "customer"} value={value} /> },
          ...(identityMode ? [{ title: '飞书关联', render: (_: unknown, row: Row) => row.identity && <Space orientation="vertical" size={0}><span>通讯录：{linkLabels[row.identity.links.login.state]}</span><span>审批：{linkLabels[row.identity.links.hr.state]}</span><span>登录：{accessLabels[row.identity.login_access]}</span></Space> }] : []),
          {
            title: "操作",
            render: (_, row) => (
              <Space>{(kind === "customers" ? customerCan("edit_customer") : can("edit_person")) && <Button onClick={() => { setCategory("data"); setEdit(row); }}>{kind === "customers" ? "管理客户" : "编辑人员"}</Button>}
                {kind === "customers" && !customerCan("edit_customer") && customerCan("set_customer_status") && row.status === "ACTIVE" && <Button onClick={() => { setCategory("status"); setEdit(row); }}>启停客户</Button>}
                {kind === "customers" && !customerCan("edit_customer") && customerCan("delete_customer") && <CustomerDeleteButton row={row} onDeleted={state.reload} deny={state.deny} />}
                {kind === "people" && can("set_person_status") && <Button onClick={() => { setCategory("status"); setEdit(row); }}>启停人员</Button>}
                {kind === "people" && (canHistory || canAssignment) && <AssignmentButton person={row} canHistory={canHistory} canChange={canAssignment} onChanged={state.reload} onDenied={state.deny} />}
              </Space>
            ),
          },
        ]}
      />
      </>}
    </EntityListPage>
  );
}

function CustomerDeleteButton({ row, onDeleted, deny }: { row: Row; onDeleted: () => void; deny: (error: Error) => void }) {
  const [open, setOpen] = useState(false);
  const mutation = useMutation(deny);
  return <><Button danger onClick={() => setOpen(true)}>删除客户</Button><Modal title="确认删除客户" open={open} okText="确认删除" cancelText="取消" okButtonProps={{ danger: true }} confirmLoading={mutation.pending} onCancel={() => { if (!mutation.pending) setOpen(false); }} onOk={() => void mutation.run(() => api.deleteCustomer(row.id), () => { setOpen(false); onDeleted(); })}><p>即将删除客户“{row.name}”（{row.code}）。已有业务引用的客户不能删除。</p>{mutation.error && <Alert type="error" title={mutation.error.message} />}</Modal></>;
}
