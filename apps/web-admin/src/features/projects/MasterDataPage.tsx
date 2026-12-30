import { canEditField, editablePayload, type FieldAccessMap } from "../../shared/finance/fieldAccess";
import dayjs from "dayjs";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { DownOutlined, UpOutlined } from "@ant-design/icons";
import { Alert, App, Button, Checkbox, DatePicker, Dropdown, Form, Input, Modal, Pagination, Select, Space, Table, Tabs, type MenuProps, type TableColumnsType } from "antd";
import { EntityListPage, FilterPanel, ScrollableListPage, ValueTag, clickableRow, type ValueTone } from "@mmos/ui";
import { ledgerSlot, type ScrollListSlots } from "../../shared/finance/ledgerSlot";
import { SlottedScrollList } from "../../shared/finance/scrollListSlots";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { api, type Capabilities, type PeopleQuery, type Schema } from "./api";
import { EMPTY_CAPABILITIES, PERMISSIONS_CHANGED_EVENT, canEditCustomerProfile, canViewCustomerSummary, hasBusinessAccess } from "./permissions";
import { FieldInputs } from "./Fields";
import { type Field } from "./fieldDefinitions";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { enumLabel } from "../../shared/presentation/enumPresentation";
import { CodeValue } from "../../shared/presentation/DataValue";
import { ResourceState } from "./ResourceState";
import { CustomerSummaryPage } from "./CustomerSummaryPage";
import { useMutation } from "./useResource";
import { AssignmentButton } from "./AssignmentButton";
import { OnboardingContractStatus, PersonnelStage } from "../hr/PersonnelStatus";
import { MonthlyCostLabelValue } from "../hr/MonthlyCostLabel";
import { HistoricalPersonCheck } from "../hr/HistoricalPersonCheck";
import { PeopleMaintenanceModal } from "../hr/PeopleMaintenanceModal";
import { employmentTypeLabel } from "../hr/employmentTypeLabels";
import { formatOnDutyDays } from "../hr/onDutyDays";
import { hrApi } from "../hr/api";
import { canReadPersonDetail } from "../hr/permissions";
import { canPreviewLinks, canReadLinks } from '../person-links/permissions';
import { LINK_ACCESS_LOST, personLinksApi, type LinkPerson, type LinkSchema } from '../person-links/api';
import { linkLabels, accessLabels } from '../person-links/presentation';
import { PersonLinkPreview } from '../person-links/PersonLinkPreview';
import { usePersonLinkResource } from '../person-links/hooks';
import { financePageFromParams, withFinanceReturnTo } from "../../shared/navigation/financeNavigation";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { spaLinkProps } from "../../shared/navigation/spaLink";
import { useClampPage, useUrlSyncedPersistedState } from "../../shared/navigation/usePersistedState";
import "./master-people.css";

const peopleStickyLayers = [
  ":scope > .erp-table-region > .master-people-tabs, :scope > .erp-table-region > .master-people-toolbar",
  ":scope > .erp-table-region > .master-people-filter-panel, :scope > .erp-table-region > .erp-filter-panel",
] as const;

const personFields: Field[] = [
  { name: "employee_no", label: "员工编号", required: true, max: 64, placeholder: "请输入员工编号" },
  { name: "name", label: "姓名", required: true, max: 128, placeholder: "请输入姓名" },
  { name: "status", label: "状态", kind: "status", required: true },
];
const customerFields: Field[] = [
  { name: "customer_name", label: "客户名称", required: true, max: 200, placeholder: "请输入客户名称" },
];
type MasterValues = Schema["CustomerInput"] & Schema["PersonInput"] & { project_prefix?: string };
type Row = {
  fieldAccess?: FieldAccessMap;
  id: number;
  values: Partial<MasterValues>;
  code: string;
  name: string;
  status: string;
  positionName?: string | null;
  departmentName?: string | null;
  workLocationName?: string | null;
  managerName?: string | null;
  employmentType?: string | null;
  hireDate?: string | null;
  companyName?: string | null;
  employmentStatus?: Schema["PersonOut"]["employment_status"];
  probationStatus?: Schema["PersonDetail"]["probation_status"];
  personnelStage?: Schema["PersonDetail"]["personnel_stage"];
  monthlyCostLabel?: Schema["PersonDetail"]["monthly_cost_label"];
  onboardingContractStatus?: Schema["PersonDetail"]["onboarding_contract_status"];
  conversionDate?: string | null;
  onDutyDays?: number | null;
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

const IDENTITY_SELECTION_COLUMN_WIDTH = 48;

const linkStateTone: Record<keyof typeof linkLabels, ValueTone> = {
  LINKED: "success",
  REVIEW_REQUIRED: "attention",
  CONFIG_UNAVAILABLE: "error",
  UNLINKED: "neutral",
};

const loginAccessTone: Record<keyof typeof accessLabels, ValueTone> = {
  ENABLED: "success",
  DISABLED: "attention",
  CONFLICT: "error",
  NOT_PROVISIONED: "neutral",
  RESTRICTED: "neutral",
};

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
  const { message } = App.useApp();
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
      onFinish={(values: MasterValues) => {
        if (confirmDelete) return;
        if (!people && row) {
          const rawChanged = Object.fromEntries(
            Object.entries(values)
              .filter(([key]) => customerForm.isFieldTouched(key as keyof MasterValues))
              .map(([key, value]) => [key, typeof value === "string" ? value.trim() : value]),
          );
          const payload = editablePayload(fieldAccess, rawChanged);
          const effective = Object.fromEntries(
            Object.entries(payload).filter(([key, value]) => {
              const current = row.values[key as keyof MasterValues];
              return (typeof current === "string" ? current.trim() : current) !== value;
            }),
          );
          if (Object.keys(effective).length === 0) {
            message.info("未修改任何内容");
            onCancel();
            return;
          }
          void mutation.run(() => api.updateCustomer(row.id, { ...effective, version: row.version! }), onSaved);
          return;
        }
        void mutation.run(async () => {
          if (people) {
            if (row) return api.updatePerson(row.id, category === "status" ? { status: values.status } : { employee_no: values.employee_no, name: values.name });
            return api.savePerson({ employee_no: values.employee_no, name: values.name, status: canSetStatus ? values.status : "ACTIVE" });
          }
          const content = JSON.stringify(values);
          if (createAttempt.current?.content !== content) createAttempt.current = { content, key: createIdempotencyKey() };
          return api.createCustomer({
            ...editablePayload(fieldAccess, { requires_quotation_signing: values.requires_quotation_signing ?? undefined }),
            customer_name: values.customer_name?.trim() ?? "",
            project_prefix: values.project_prefix?.trim().toUpperCase() ?? "",
            idempotency_key: createAttempt.current.key,
          });
        }, onSaved);
      }}
    >
      {(people || !row) && <Alert
        type="info"
        style={{ marginBottom: 16 }}
        title={
          people
            ? "已关联账号的员工编号不可更改。"
            : "项目编号前缀创建后不可修改。"
        }
      />}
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
      <FieldInputs rejectBlankText fields={people ? row ? category === "status" ? personFields.slice(2) : personFields.slice(0, 2) : canSetStatus ? personFields : personFields.slice(0, 2) : customerFields.filter(field => canEditField(fieldAccess, field.name)).filter(field => category === "status" ? field.name === "status" : field.name !== "status" || canSetStatus && row?.status !== "INACTIVE")} />
      {!people && !row && <Form.Item name="project_prefix" label="项目编号前缀" validateFirst extra="1–16 位字母或数字，统一大写；创建后不可修改。" rules={[
        { required: true, whitespace: true, message: "请填写项目编号前缀" },
        {
          validator: (_, value: unknown) => {
            if (typeof value !== "string" || !value.trim()) return Promise.resolve();
            return /^[A-Za-z0-9]{1,16}$/.test(value.trim())
              ? Promise.resolve()
              : Promise.reject(new Error("前缀须为1至16位英文字母或数字"));
          },
        },
      ]}><Input maxLength={16} placeholder="例如 MC" /></Form.Item>}
      {!people && category !== "status" && canEditField(fieldAccess, "requires_quotation_signing") && <Form.Item name="requires_quotation_signing" valuePropName="checked" extra="勾选后，新立项项目须签单后启动。"><Checkbox>是否需要签单</Checkbox></Form.Item>}
      {mutation.error && !confirmDelete && <Alert type="error" style={{ marginBottom: 16 }} title={mutation.error.message} />}
      <div className="customer-modal-actions">
        {!people && row && canDelete && (
          <Button
            danger
            className="customer-modal-danger"
            disabled={mutation.pending || confirmDelete}
            onClick={() => { mutation.reset(); setConfirmDelete(true); }}
          >
            删除客户
          </Button>
        )}
        <Button disabled={mutation.pending} onClick={onCancel}>
          {people && row ? "取消编辑" : "取消"}
        </Button>
        <Button type="primary" htmlType="submit" disabled={mutation.pending || confirmDelete} loading={mutation.pending}>
          {people ? "保存人员" : "保存客户"}
        </Button>
      </div>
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
      onCancel={() => { if (!mutation.pending) { mutation.reset(); setConfirmDelete(false); } }}
      onOk={() => void mutation.run(() => api.deleteCustomer(row.id, row.version!), onDeleted)}
    >
      <p>即将删除客户“{row.name}”（{row.code}）。</p>
      <p>删除不可恢复；已被业务引用的客户请改为停用。</p>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
    </Modal>}
    </>
  );
}
type PeopleFilters = Pick<PeopleQuery, "department_id" | "position_id" | "work_location_id" | "manager_id" | "employment_type" | "employment_status" | "personnel_stage" | "onboarding_contract_status" | "hire_from" | "hire_to" | "cost_label_pending" | "cost_month">;
type LinkFilters = Pick<LinkSchema["PersonLinkPeopleQuery"], "login_state" | "hr_state">;
type PeopleViewState = {
  search: string;
  page: number;
  identityMode: boolean;
  linkFilters: LinkFilters;
  peopleFilters: PeopleFilters;
};
type CustomerViewState = {
  search: string;
  page: number;
};

const DEFAULT_PEOPLE_STATE: PeopleViewState = {
  search: "",
  page: 1,
  identityMode: false,
  linkFilters: { login_state: "", hr_state: "" },
  peopleFilters: {},
};
const DEFAULT_CUSTOMER_STATE: CustomerViewState = {
  search: "",
  page: 1,
};
const PEOPLE_URL_PARAMS = ["search", "identity_links"] as const;
const CUSTOMER_URL_PARAMS = ["customer_search", "customer_page"] as const;

function countAdvancedPeopleFilters(filters: PeopleFilters): number {
  return [
    filters.work_location_id != null,
    filters.manager_id != null,
    Boolean(filters.personnel_stage),
    Boolean(filters.onboarding_contract_status),
    Boolean(filters.hire_from || filters.hire_to),
  ].filter(Boolean).length;
}

function normalizePeopleViewState(raw: unknown, fallback: PeopleViewState): PeopleViewState {
  if (!raw || typeof raw !== "object") return fallback;
  const candidate = raw as Partial<PeopleViewState>;
  const page = typeof candidate.page === "number" && Number.isInteger(candidate.page) && candidate.page >= 1 ? candidate.page : 1;
  const rawLinks = candidate.linkFilters && typeof candidate.linkFilters === "object" ? candidate.linkFilters : undefined;
  const rawPeople = candidate.peopleFilters && typeof candidate.peopleFilters === "object" ? candidate.peopleFilters : {};
  const peopleFilters: PeopleFilters = { ...rawPeople };
  if (peopleFilters.hire_from && peopleFilters.hire_to && peopleFilters.hire_from > peopleFilters.hire_to) {
    delete peopleFilters.hire_from;
    delete peopleFilters.hire_to;
  }
  return {
    search: typeof candidate.search === "string" ? candidate.search : "",
    page,
    identityMode: typeof candidate.identityMode === "boolean" ? candidate.identityMode : false,
    linkFilters: {
      login_state: typeof rawLinks?.login_state === "string" ? rawLinks.login_state : "",
      hr_state: typeof rawLinks?.hr_state === "string" ? rawLinks.hr_state : "",
    },
    peopleFilters,
  };
}

function normalizeCustomerViewState(raw: unknown, fallback: CustomerViewState): CustomerViewState {
  if (!raw || typeof raw !== "object") return fallback;
  const candidate = raw as Partial<CustomerViewState>;
  const page = typeof candidate.page === "number" && Number.isInteger(candidate.page) && candidate.page >= 1 ? candidate.page : 1;
  return {
    search: typeof candidate.search === "string" ? candidate.search : "",
    page,
  };
}

function stripQueryParams(keys: readonly string[]) {
  if (typeof window === "undefined") return;
  const params = new URLSearchParams(window.location.search);
  let changed = false;
  for (const key of keys) {
    if (params.has(key)) {
      params.delete(key);
      changed = true;
    }
  }
  if (!changed) return;
  const nextSearch = params.toString();
  const nextUrl = window.location.pathname + (nextSearch ? `?${nextSearch}` : "") + window.location.hash;
  window.history.replaceState(window.history.state, "", nextUrl);
}

export function MasterDataPage({ kind, capabilities = EMPTY_CAPABILITIES, manageAssignments = false, manageDirectorySync = false, navigate }: { kind: "people" | "customers"; capabilities?: Capabilities; manageAssignments?: boolean; manageDirectorySync?: boolean; navigate?: (path: string) => void }) {
  const defaultPeopleFilters: PeopleFilters =
    kind === "people" && capabilities.permissions_mode === "GRANULAR"
      ? { employment_status: "EMPLOYED" }
      : {};
  const [peopleState, setPeopleState] = useUrlSyncedPersistedState<PeopleViewState>({
    slotKey: "hr.people",
    defaultValue: { ...DEFAULT_PEOPLE_STATE, peopleFilters: defaultPeopleFilters },
    ownedParams: PEOPLE_URL_PARAMS,
    hasExplicitUrl: (params) => params.has("search") || params.get("identity_links") === "1",
    readFromUrl: (params) => {
      const isIdentityLinks = params.get("identity_links") === "1";
      const urlSearch = params.get("search") ?? "";
      const explicitStatus = params.get("employment_status");
      const validExplicitStatus =
        explicitStatus === "PENDING_ONBOARDING" ||
        explicitStatus === "EMPLOYED" ||
        explicitStatus === "LEAVING" ||
        explicitStatus === "LEFT"
          ? explicitStatus
          : undefined;
      const hasSearch = Boolean(urlSearch.trim());
      const nextPeopleFilters: PeopleFilters = validExplicitStatus
        ? { employment_status: validExplicitStatus }
        : !isIdentityLinks && !hasSearch && capabilities.permissions_mode === "GRANULAR"
          ? { employment_status: "EMPLOYED" }
          : {};
      return {
        search: urlSearch,
        page: 1,
        identityMode: isIdentityLinks,
        linkFilters: { login_state: "", hr_state: "" },
        peopleFilters: nextPeopleFilters,
      };
    },
    writeToUrl: () => {},
    normalize: normalizePeopleViewState,
    enabled: kind === "people",
    mirrorUrl: false,
  });
  const [customerState, setCustomerState, resetCustomerState] = useUrlSyncedPersistedState<CustomerViewState>({
    slotKey: "finance.customers",
    defaultValue: DEFAULT_CUSTOMER_STATE,
    ownedParams: CUSTOMER_URL_PARAMS,
    readFromUrl: (params) => ({
      search: params.get("customer_search") ?? "",
      page: financePageFromParams(params, "customer_page"),
    }),
    writeToUrl: (value, params) => {
      if (value.search) params.set("customer_search", value.search);
      if (value.page > 1) params.set("customer_page", String(value.page));
    },
    normalize: normalizeCustomerViewState,
    enabled: kind === "customers",
  });
  const search = kind === "people" ? peopleState.search : customerState.search;
  const page = kind === "people" ? peopleState.page : customerState.page;
  const identityMode = kind === "people" ? peopleState.identityMode : false;
  const linkFilters = peopleState.linkFilters;
  const peopleFilters = peopleState.peopleFilters;
  const [advancedOpen, setAdvancedOpen] = useState(() => countAdvancedPeopleFilters(peopleFilters) > 0);
  const scopedMode = kind === 'people' && canReadLinks(capabilities) && identityMode;
  const showPeopleFilters = kind === "people" && capabilities.permissions_mode === "GRANULAR" && !scopedMode;
  const canReadCustomers = hasBusinessAccess(capabilities, "annotation.view_customers");
  const metadataPermissions = JSON.stringify(capabilities);
  const filterMetadata = usePersonLinkResource(useCallback(async (signal: AbortSignal) => {
    if (!showPeopleFilters) return undefined;
    const data = await api.people({ search: "", offset: 0, limit: 1, include_filter_options: true }, signal);
    return { permissions: metadataPermissions, options: data.filter_options };
  }, [showPeopleFilters, metadataPermissions]), { refreshOnPermissionsChanged: true, notifyDenied: false });
  const surfaceKey = `${kind}:${scopedMode}`;
  const [settled, setSettled] = useState<{ surfaceKey: string; data: { basis: string; count: number; items: Row[] } } | null>(null);
  const basis = `${kind}:${search}:${page}:${scopedMode}:${linkFilters.login_state}:${linkFilters.hr_state}:${showPeopleFilters}:${JSON.stringify(peopleFilters)}`;
  const loader = useCallback(
    async (signal: AbortSignal) => {
      const query = { search, offset: (page - 1) * 20, limit: 20 };
      if (kind === "people") {
        const identities = scopedMode ? await personLinksApi.people({ ...linkFilters, q: search, offset: query.offset, limit: 20 }, signal) : undefined;
        const data = identities ? { count: identities.count, items: identities.items.map(row => row.person) } : await api.people(showPeopleFilters ? { ...query, ...peopleFilters } : query, signal);
        const result = {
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
            workLocationName: row.current_work_location?.name,
            managerName: row.current_manager?.name,
            employmentType: row.employment_type,
            hireDate: row.hire_date ?? row.probation_start_date,
            companyName: row.current_company?.name,
            employmentStatus: row.employment_status,
            probationStatus: row.probation_status,
            personnelStage: row.personnel_stage,
            monthlyCostLabel: row.monthly_cost_label,
            onboardingContractStatus: row.onboarding_contract_status,
            conversionDate: row.conversion_date,
            onDutyDays: row.on_duty_days,
            identity: identities?.items.find(identity => identity.person_id === row.person_id),
          })),
        };
        if (!signal.aborted) setSettled({ surfaceKey, data: result });
        return result;
      }
      const data = canReadCustomers ? await api.customers(query, signal) : { count: 0, items: [] };
      const result = {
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
      if (!signal.aborted) setSettled({ surfaceKey, data: result });
      return result;
    },
    [kind, search, page, scopedMode, linkFilters, peopleFilters, showPeopleFilters, basis, canReadCustomers, surfaceKey],
  );
  const state = usePersonLinkResource<{ basis: string; count: number; items: Row[]; filterOptions?: Schema["PeopleFilterOptions"] | null }>(loader, { refreshOnPermissionsChanged: true, preserveDataOnReload: true, notifyDenied: scopedMode });
  useEffect(() => {
    const clear = () => setSettled(null);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  const reload = () => { filterMetadata.reload(); state.reload(); };
  const handleClampPage = useCallback((nextPage: number) => {
    if (kind === "people") {
      setPeopleState((prev) => (prev.page === nextPage ? prev : { ...prev, page: nextPage }));
    } else {
      setCustomerState((prev) => (prev.page === nextPage ? prev : { ...prev, page: nextPage }));
    }
  }, [kind, setPeopleState, setCustomerState]);
  useClampPage(state.data?.basis === basis ? state.data.count : undefined, page, 20, handleClampPage);
  const deny = state.deny;
  useEffect(() => {
    if (!scopedMode) return;
    const revoke = (event: Event) => {
      setSettled(null);
      deny((event as CustomEvent<Error>).detail);
    };
    window.addEventListener(LINK_ACCESS_LOST, revoke);
    return () => window.removeEventListener(LINK_ACCESS_LOST, revoke);
  }, [scopedMode, deny]);
  const currentData = state.data && state.data.basis === basis
    ? state.data
    : !state.error && settled && settled.surfaceKey === surfaceKey
      ? settled.data
      : undefined;
  const tableLoading = state.loading || !state.data || state.data.basis !== basis;
  if (!currentData || state.error || (showPeopleFilters && filterMetadata.error))
    return kind === "customers" && canReadCustomers
      ? <ScrollableListPage title="客户管理" showTitle={false}><ResourceState error={state.error ?? filterMetadata.error} reload={reload} /></ScrollableListPage>
      : (
      <EntityListPage title={kind === "people" ? "人员主库" : "客户管理"} showHeader={kind !== "people"}>
        <ResourceState error={state.error ?? filterMetadata.error} reload={reload} />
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
      peopleFilters={peopleFilters}
      advancedOpen={advancedOpen}
      onAdvancedOpen={setAdvancedOpen}
      onPeopleFilters={value => {
        const sanitized = { ...value };
        if (sanitized.hire_from && sanitized.hire_to && sanitized.hire_from > sanitized.hire_to) {
          sanitized.hire_to = sanitized.hire_from;
        }
        setPeopleState(prev => ({ ...prev, peopleFilters: sanitized, page: 1 }));
      }}
      onIdentityMode={value => {
        if (!value) stripQueryParams(["identity_links"]);
        setPeopleState(prev => ({ ...prev, identityMode: value, page: 1, linkFilters: { login_state: '', hr_state: '' } }));
      }}
      onLinkFilters={value => setPeopleState(prev => ({ ...prev, linkFilters: value, page: 1 }))}
      onClearFilters={() => {
        if (kind === "people") {
          stripQueryParams(["search"]);
          setPeopleState(prev => ({
            ...DEFAULT_PEOPLE_STATE,
            peopleFilters: !prev.identityMode && capabilities.permissions_mode === "GRANULAR" ? { employment_status: "EMPLOYED" } : {},
            identityMode: prev.identityMode,
          }));
        } else {
          resetCustomerState();
        }
      }}
      search={search}
      page={page}
      tableLoading={tableLoading}
      state={{ data: { ...currentData, filterOptions: showPeopleFilters && filterMetadata.data?.permissions === metadataPermissions ? filterMetadata.data.options : undefined }, reload, deny: (error: Error) => { setSettled(null); state.deny(error); } }}
      onSearch={(value) => {
        if (kind === "people") {
          stripQueryParams(["search"]);
          setPeopleState(prev => ({ ...prev, search: value, page: 1 }));
        } else {
          setCustomerState(prev => ({ ...prev, search: value, page: 1 }));
        }
        state.reload();
      }}
      onPageChange={(value) => {
        if (kind === "people") {
          setPeopleState(prev => ({ ...prev, page: value }));
        } else {
          setCustomerState(prev => ({ ...prev, page: value }));
        }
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
  tableLoading,
  state,
  onSearch,
  onPageChange,
  identityMode,
  linkFilters,
  peopleFilters,
  advancedOpen,
  onAdvancedOpen,
  onPeopleFilters,
  onIdentityMode,
  onLinkFilters,
  onClearFilters,
}: {
  kind: "people" | "customers";
  capabilities: Capabilities;
  navigate?: (path: string) => void;
  manageAssignments: boolean;
  manageDirectorySync: boolean;
  search: string;
  page: number;
  tableLoading: boolean;
  state: {
    data: { count: number; items: Row[]; filterOptions?: Schema["PeopleFilterOptions"] | null };
    reload: () => void;
    deny: (error: Error) => void;
  };
  onSearch: (value: string) => void;
  onPageChange: (value: number) => void;
  identityMode: boolean;
  peopleFilters: PeopleFilters;
  advancedOpen: boolean;
  onAdvancedOpen: (open: boolean) => void;
  onPeopleFilters: (value: PeopleFilters) => void;
  linkFilters: LinkFilters;
  onIdentityMode: (value: boolean) => void;
  onLinkFilters: (value: LinkFilters) => void;
  onClearFilters: () => void;
}) {
  const { message } = App.useApp();
  const [edit, setEdit] = useState<Row | null | undefined>();
  const [category, setCategory] = useState<"data" | "status">("data");
  const selectionScope = `${kind}:${identityMode}:${search}:${page}:${linkFilters.login_state}:${linkFilters.hr_state}`;
  const [selection, setSelection] = useState<{ scope: string; ids: number[] }>({ scope: selectionScope, ids: [] });
  const [preview, setPreview] = useState(false);
  if (selection.scope !== selectionScope) {
    setSelection({ scope: selectionScope, ids: [] });
    if (preview) setPreview(false);
  }
  const selected = selection.scope === selectionScope ? selection.ids : [];
  const setSelected = (ids: number[]) => setSelection({ scope: selectionScope, ids });
  const [historicalCheck, setHistoricalCheck] = useState(false);
  const [maintenanceOpen, setMaintenanceOpen] = useState(false);
  const sourceSync = useMutation(state.deny);
  const reloadRef = useRef(state.reload);
  useEffect(() => {
    reloadRef.current = state.reload;
  }, [state.reload]);
  const [sourceSyncResult, setSourceSyncResult] = useState<Schema["PersonnelSourceBatchSyncOut"]>();
  const [sourceSyncJobId, setSourceSyncJobId] = useState<number | null>(null);
  const [sourceSyncPollError, setSourceSyncPollError] = useState<string>();
  useEffect(() => {
    if (sourceSyncJobId === null) return;
    let cancelled = false;
    let attempts = 0;
    const maxAttempts = 200;
    const controller = new AbortController();
    const poll = async () => {
      attempts += 1;
      if (attempts > maxAttempts) {
        setSourceSyncJobId(null);
        setSourceSyncPollError("人员同步等待超时，请稍后手动刷新列表确认结果");
        return;
      }
      try {
        const status = await hrApi.peopleFeishuSourceSyncStatus(sourceSyncJobId, controller.signal);
        if (cancelled) return;
        setSourceSyncResult(status);
        if (status.state === "completed") {
          setSourceSyncJobId(null);
          void message.success?.(`已同步 ${status.synced} 名人员的飞书资料`);
          reloadRef.current();
        } else if (status.state === "failed" || status.state === "unconfigured") {
          setSourceSyncJobId(null);
          setSourceSyncPollError(status.error_message || "飞书人员来源同步失败，请稍后重试");
        }
      } catch (err) {
        if (!cancelled && !(err instanceof DOMException && err.name === "AbortError")) {
          setSourceSyncJobId(null);
          setSourceSyncPollError(err instanceof Error ? err.message : "同步状态查询失败");
        }
      }
    };
    const timer = window.setInterval(() => { void poll(); }, 3000);
    return () => {
      cancelled = true;
      controller.abort();
      window.clearInterval(timer);
    };
  }, [sourceSyncJobId, message]);
  const standardPeople = kind === "people" && capabilities.permissions_mode === "GRANULAR" && !identityMode;
  const title = kind === "people" ? "人员" : "客户";
  const can = (code: string) => hasBusinessAccess(capabilities, `hr.${code}`);
  const customerCan = (code: string) => hasBusinessAccess(capabilities, `annotation.${code}`);
  const customerRead = customerCan("view_customers");
  const legacyPeopleWrite = kind === "people" && capabilities.permissions_mode === "LEGACY";
  const editorAllowed = edit === undefined || (kind === "customers"
    ? customerCan(edit === null ? "create_customer" : category === "status" ? "set_customer_status" : "edit_customer") && (edit === null || customerRead)
    : legacyPeopleWrite && can(edit === null ? "create_person" : category === "status" ? "set_person_status" : "edit_person"));
  if (edit !== undefined && !editorAllowed) setEdit(undefined);
  const canCheckHistorical = standardPeople && can("view_people") && can("create_person");
  if (historicalCheck && !canCheckHistorical) setHistoricalCheck(false);
  const canHistory = can("view_assignment_history");
  const canAssignment = can("change_primary_assignment") || (capabilities.permissions_mode === "LEGACY" && manageAssignments);
  // Customers use the viewport-locked frame; people keep the page-scrolling list.
  const framedCustomers = kind === "customers" && customerRead;
  const peopleToolItems: MenuProps["items"] = kind === "people" ? [
    ...(can("edit_person") ? [{ key: "maintenance", label: "数据维护同步", onClick: () => setMaintenanceOpen(true) }] : []),
    ...(canCheckHistorical ? [{ key: "historical", label: "历史人员补录预检", onClick: () => setHistoricalCheck(true) }] : []),
    ...(manageDirectorySync ? [{ key: "sync-center", label: <a {...spaLinkProps("/directory-sync", navigate)}>飞书同步中心</a> }] : []),
    ...(canReadLinks(capabilities) && !identityMode ? [{ key: "identity-links", label: "身份批量关联", onClick: () => onIdentityMode(true) }] : []),
  ] : [];
  const peopleActions = (
    <Space wrap>
      <Button loading={tableLoading} onClick={state.reload}>刷新</Button>
      {can("view_people") && <Button loading={sourceSync.pending || sourceSyncJobId !== null} onClick={() => {
        setSourceSyncPollError(undefined);
        void sourceSync.run(
          () => hrApi.syncPeopleFeishuSources(),
          summary => {
            setSourceSyncResult(summary);
            if ((summary.state === "queued" || summary.state === "running") && summary.job_id) {
              setSourceSyncJobId(summary.job_id);
              void message.success?.("已提交飞书人员资料同步任务，后台正在异步拉取…");
            } else {
              void message.success?.(`已同步 ${summary.synced} 名人员的飞书资料`);
              state.reload();
            }
          },
        );
      }}>同步人员</Button>}
      {legacyPeopleWrite && can("create_person") && <Button type="primary" onClick={() => { setCategory("data"); setEdit(null); }}>
        新建人员
      </Button>}
      {canReadLinks(capabilities) && identityMode && <Button onClick={() => onIdentityMode(false)}>返回完整人员列表</Button>}
      {peopleToolItems.length > 0 && (
        <Dropdown menu={{ items: peopleToolItems }} trigger={["click"]}>
          <Button>维护工具 <DownOutlined /></Button>
        </Dropdown>
      )}
    </Space>
  );
  const canCreateCustomer = customerCan("create_customer");
  const actions = canCreateCustomer ? (
    <Space wrap>
      <Button type="primary" onClick={() => { setCategory("data"); setEdit(null); }}>
        新建{title}
      </Button>
    </Space>
  ) : undefined;
  const renderEditor = (reload: () => void) => edit !== undefined && editorAllowed && (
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
        reload();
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
  );
  if (kind === "customers" && !customerRead && canViewCustomerSummary(capabilities)) {
    return <CustomerSummaryPage capabilities={capabilities} renderActions={reload => <>{actions}{renderEditor(reload)}</>} />;
  }
  const advancedFilterCount = countAdvancedPeopleFilters(peopleFilters);
  const Shell = framedCustomers ? FrameContent : EntityListPage;
  const renderRowName = (value: string, row: Row) => {
    const linkable = navigate && (kind !== "people" || (standardPeople && canReadPersonDetail(capabilities)));
    const href = kind === "customers" ? withFinanceReturnTo(`/finance/customers/${row.id}`) : `/people/${row.id}`;
    return linkable ? <a href={href} onClick={event => {
      if (event.button === 0 && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
        event.preventDefault();
        navigate(href);
      }
    }}>{value}</a> : value;
  };
  const renderRowActions = (_: unknown, row: Row) => {
    const editable = kind === "customers" ? canEditCustomerProfile(capabilities, row.fieldAccess) : legacyPeopleWrite && can("edit_person");
    return <Space>
      {editable && <Button onClick={() => { setCategory("data"); setEdit(row); }}>{kind === "customers" ? "管理客户" : "编辑人员"}</Button>}
      {kind === "customers" && !editable && customerCan("delete_customer") && <CustomerDeleteButton row={row} onDeleted={state.reload} deny={state.deny} />}
      {legacyPeopleWrite && can("set_person_status") && <Button onClick={() => { setCategory("status"); setEdit(row); }}>启停人员</Button>}
      {kind === "people" && (canHistory || canAssignment) && <AssignmentButton person={row} canHistory={canHistory} canChange={canAssignment} onChanged={state.reload} onDenied={state.deny} />}
    </Space>;
  };
  const identityColumns: TableColumnsType<Row> = [
    { title: "姓名", dataIndex: "name", fixed: "left", width: 120, render: renderRowName },
    { title: "工号", dataIndex: "code", fixed: "left", width: 200, render: (value: string) => <CodeValue value={value} /> },
    {
      title: "通讯录关联状态",
      key: "login_link_state",
      width: 144,
      render: (_: unknown, row: Row) => row.identity
        ? <ValueTag label={linkLabels[row.identity.links.login.state]} tone={linkStateTone[row.identity.links.login.state]} detail={row.identity.links.login.reason || undefined} />
        : "—",
    },
    {
      title: "审批关联状态",
      key: "hr_link_state",
      width: 140,
      render: (_: unknown, row: Row) => row.identity
        ? <ValueTag label={linkLabels[row.identity.links.hr.state]} tone={linkStateTone[row.identity.links.hr.state]} detail={row.identity.links.hr.reason || undefined} />
        : "—",
    },
    {
      title: "登录访问",
      key: "login_access",
      width: 112,
      render: (_: unknown, row: Row) => row.identity
        ? <ValueTag label={accessLabels[row.identity.login_access]} tone={loginAccessTone[row.identity.login_access]} />
        : "—",
    },
    { title: "公司", dataIndex: "companyName", width: 240, render: (value: string | null | undefined) => value ?? "未确认" },
    { title: "所属部门", dataIndex: "departmentName", width: 168, render: (value: string | null | undefined) => value ?? "未分配" },
    { title: "公司职位", dataIndex: "positionName", width: 190, render: (value: string | null | undefined) => value ?? "未分配" },
    { title: "员工类型", dataIndex: "employmentType", width: 112, render: (value: string | null | undefined) => (value ? employmentTypeLabel(value) : null) ?? "—" },
    { title: "工作地点", dataIndex: "workLocationName", width: 128, render: (value: string | null | undefined) => value ?? "未指定" },
    { title: "直属经理", dataIndex: "managerName", width: 120, render: (value: string | null | undefined) => value ?? "—" },
    { title: "在职状态", dataIndex: "employmentStatus", width: 110, render: (value: Row["employmentStatus"]) => value ? <EnumTag domain="employment" value={value} /> : "待确认" },
    { title: "试用阶段", dataIndex: "probationStatus", width: 110, render: (value: Row["probationStatus"]) => <EnumTag domain="probation" value={value ?? "UNKNOWN"} /> },
    { title: "转正日期", dataIndex: "conversionDate", width: 124, render: (value: string | null | undefined) => value ?? "—" },
    { title: "入职日期", dataIndex: "hireDate", width: 124, render: (value: string | null | undefined) => value ?? "—" },
    { title: "在岗时长", dataIndex: "onDutyDays", width: 116, onHeaderCell: () => ({ style: { whiteSpace: "nowrap" } }), onCell: () => ({ style: { whiteSpace: "nowrap" } }), render: (value: number | null | undefined, row: Row) => formatOnDutyDays(value, row.employmentStatus, row.hireDate) },
    { title: "档案状态", dataIndex: "status", width: 112, render: (value: string) => <EnumTag domain="person" value={value} /> },
    { title: "操作", fixed: "right", width: legacyPeopleWrite ? 320 : 132, render: renderRowActions },
  ];
  const identityScrollX = identityColumns.reduce(
    (sum, column) => sum + (typeof column.width === "number" ? column.width : 120),
    canPreviewLinks(capabilities) ? IDENTITY_SELECTION_COLUMN_WIDTH : 0,
  );
  const standardColumns: TableColumnsType<Row> = [
    { title: kind === "people" ? (standardPeople ? "员工编号" : "工号") : "编号", dataIndex: "code",
      ...(standardPeople ? { fixed: "left" as const, width: 145 } : kind === "customers" ? { width: 160 } : { width: 145 }),
      render: (value: string) => <CodeValue value={value} /> },
    {
      title: kind === "people" ? (standardPeople ? "员工姓名" : "姓名") : "客户名称",
      dataIndex: "name",
      ...(standardPeople ? { fixed: "left" as const, width: 150 } : { width: 160 }),
      render: renderRowName,
    },
    ...(kind === "people"
      ? [
          { title: "员工类型", dataIndex: "employmentType", width: 112, render: (value: string | null | undefined) => (value ? employmentTypeLabel(value) : null) ?? "—" },
          { title: "所属部门", dataIndex: "departmentName", width: 160, render: (value: string | null | undefined) => value ?? "未分配" },
          ...(!standardPeople ? [
            { title: "公司", dataIndex: "companyName", width: 220, render: (value: string | null | undefined) => value ?? "未确认" },
            { title: "试用阶段", dataIndex: "probationStatus", width: 108, render: (value: Row["probationStatus"]) => <EnumTag domain="probation" value={value ?? 'UNKNOWN'} /> },
            { title: "转正日期", dataIndex: "conversionDate", width: 120, render: (value: string | null | undefined) => value ?? '—' },
          ] : []),
          { title: standardPeople ? "岗位" : "公司职位", dataIndex: "positionName", width: 248, ellipsis: true, render: (value: string | null | undefined) => value ?? "未分配" },
          ...(standardPeople ? [{ title: "人员成本级别", width: 140, render: (_: unknown, row: Row) => <MonthlyCostLabelValue record={row.monthlyCostLabel} /> }] : []),
          { title: "工作地点", dataIndex: "workLocationName", width: 132, render: (value: string | null | undefined) => value ?? "未指定" },
          { title: "直属经理", dataIndex: "managerName", width: 116, render: (value: string | null | undefined) => value ?? "—" },
          ...(!standardPeople ? [
            { title: "入职日期", dataIndex: "hireDate", width: 120, onCell: () => ({ style: { whiteSpace: "nowrap" } }), render: (value: string | null | undefined) => value ?? "—" },
            { title: "在岗时长", dataIndex: "onDutyDays", width: 116, onHeaderCell: () => ({ style: { whiteSpace: "nowrap" } }), onCell: () => ({ style: { whiteSpace: "nowrap" } }), render: (value: number | null | undefined, row: Row) => formatOnDutyDays(value, row.employmentStatus, row.hireDate) },
          ] : []),
          { title: "在职状态", dataIndex: "employmentStatus", width: 108, render: (value: Row["employmentStatus"]) => value ? <EnumTag domain="employment" value={value} /> : "待确认" },
          ...(standardPeople ? [
            { title: "人员阶段", width: 112, render: (_: unknown, row: Row) => <PersonnelStage value={row.personnelStage} /> },
            { title: "入职日期", dataIndex: "hireDate", width: 120, onCell: () => ({ style: { whiteSpace: "nowrap" } }), render: (value: string | null | undefined) => value ?? "—" },
            { title: "在岗时长", dataIndex: "onDutyDays", width: 116, onHeaderCell: () => ({ style: { whiteSpace: "nowrap" } }), onCell: () => ({ style: { whiteSpace: "nowrap" } }), render: (value: number | null | undefined, row: Row) => formatOnDutyDays(value, row.employmentStatus, row.hireDate) },
            { title: "入职合同状态", width: 128, render: (_: unknown, row: Row) => <OnboardingContractStatus value={row.onboardingContractStatus} /> },
          ] : []),
        ]
      : []),
    ...(kind === "customers"
      ? [
          { title: "项目编号前缀", dataIndex: "prefix", width: 180, render: (value: string | null) => <CodeValue value={value} /> },
        ]
      : []),
    ...(kind === "people" && !standardPeople ? [{ title: "档案状态", dataIndex: "status", width: 108, render: (value: string) => <EnumTag domain="person" value={value} /> }] : []),
    {
      title: "操作",
      ...(kind === "customers"
        ? { width: 160 }
        : { fixed: "right" as const, width: legacyPeopleWrite ? 268 : 136 }),
      render: renderRowActions,
    },
  ];
  const standardScrollX = standardColumns.reduce(
    (sum, column) => sum + (typeof column.width === "number" ? column.width : 120),
    0,
  );
  const isIdentityTable = kind === "people" && identityMode;
  const renderList = (slots?: ScrollListSlots) => (
    <Shell
      title={kind === "people" ? "人员主库" : "客户管理"}
      showHeader={kind !== "people"}
      className={kind === "people" ? "erp-sticky-list master-people-page" : undefined}
      stickyLayers={kind === "people" ? peopleStickyLayers : undefined}
      actions={kind === "people" ? undefined : actions}
    >
      {standardPeople ? (
        <Tabs
          className="master-people-tabs"
          activeKey={peopleFilters.employment_status ?? "ALL"}
          onChange={key => onPeopleFilters({
            ...peopleFilters,
            employment_status: key === "ALL" ? undefined : (key as PeopleFilters["employment_status"]),
          })}
          tabBarExtraContent={peopleActions}
          items={[
            { key: "ALL", label: "全部" },
            { key: "EMPLOYED", label: "在职" },
            { key: "PENDING_ONBOARDING", label: "待入职" },
            { key: "LEAVING", label: "离职中" },
            { key: "LEFT", label: "已离职" },
          ]}
        />
      ) : (
        kind === "people" && <div className="master-people-toolbar">{peopleActions}</div>
      )}
      {(sourceSync.error || sourceSyncPollError) && <Alert type="error" showIcon title={sourceSync.error?.message || sourceSyncPollError} />}
      {sourceSyncResult && (sourceSyncResult.state === "queued" || sourceSyncResult.state === "running") && (
        <Alert type="info" showIcon title="正在后台同步飞书人员来源资料，完成后将自动刷新列表…" />
      )}
      {sourceSyncResult && sourceSyncResult.state === "completed" && <Alert type="success" showIcon closable onClose={() => setSourceSyncResult(undefined)}
        title={`飞书人员来源同步完成：已同步 ${sourceSyncResult.synced} 人（飞书共 ${sourceSyncResult.source_records} 条，未匹配 ${sourceSyncResult.unmatched} 人${sourceSyncResult.ambiguous ? `，工号重复待核对 ${sourceSyncResult.ambiguous} 人` : ""}）`} />}
      {canCheckHistorical && historicalCheck && <HistoricalPersonCheck onClose={() => setHistoricalCheck(false)} onImported={id => { setHistoricalCheck(false); state.reload(); if (navigate && canReadPersonDetail(capabilities)) navigate(`/people/${id}`); }} />}
      {kind === "people" && can("edit_person") && maintenanceOpen && (
        <PeopleMaintenanceModal
          open
          onClose={() => setMaintenanceOpen(false)}
          onChanged={state.reload}
          onDeny={state.deny}
        />
      )}
      {identityMode && <><Alert type="info" title="仅显示同时具备人员、集成读取权限的人员。" />{canPreviewLinks(capabilities) && <Space wrap><span>仅选择当前页人员，每批最多 100 人</span><Button type="primary" disabled={!selected.length || selected.length > 100} onClick={() => setPreview(true)}>预检已选人员（{selected.length}/100）</Button><Button disabled={!selected.length} onClick={() => setSelected([])}>清空选择</Button></Space>}</>}
      {identityMode && preview && <PersonLinkPreview personIds={selected} people={state.data.items.flatMap(row => row.identity && selected.includes(row.id) ? [row.identity] : [])} capabilities={capabilities} onClose={() => setPreview(false)} onApplied={state.reload} />}
      {renderEditor(state.reload)}
      {kind === "customers" && !customerRead ? <Alert type="info" title="可新增客户，当前未授权查看客户列表。" /> : <>
      {ledgerSlot(slots?.filters, standardPeople ? (
        <section className="erp-filter-panel master-people-filter-panel" aria-label="筛选条件">
          <div className="master-people-filter-primary">
            <ControlledSearchInput
              aria-label="搜索人员"
              placeholder="搜索人员编号或名称"
              value={search}
              submitOnEmptyChange
              onSearch={onSearch}
            />
            {([
              ["department_id", "所属部门", state.data.filterOptions?.departments],
              ["position_id", "岗位", state.data.filterOptions?.positions],
            ] as const).map(([field, label, options]) => (
              <Select<number>
                key={field} aria-label={`筛选${label}`} placeholder={label} allowClear
                value={peopleFilters[field]}
                onChange={value => onPeopleFilters({ ...peopleFilters, [field]: value })}
                options={options?.map(option => ({ value: option.id, label: option.name, code: option.code }))}
                showSearch={{ optionFilterProp: ["label", "code"] }}
                optionRender={option => `${option.label}（${option.data.code}）`}
              />
            ))}
            <Select<string>
              aria-label="筛选员工类型" placeholder="员工类型" allowClear
              value={peopleFilters.employment_type}
              onChange={value => onPeopleFilters({ ...peopleFilters, employment_type: value })}
              options={state.data.filterOptions?.employment_types.map(value => ({ value, label: employmentTypeLabel(value) ?? value }))}
            />
            <Checkbox
              checked={!!peopleFilters.cost_label_pending}
              onChange={event =>
                onPeopleFilters({
                  ...peopleFilters,
                  cost_label_pending: event.target.checked || undefined,
                  cost_month: event.target.checked ? peopleFilters.cost_month : undefined,
                })
              }
            >
              仅看待补标签
            </Checkbox>
            {peopleFilters.cost_label_pending && (
              <DatePicker
                aria-label="待补标签核查月份"
                picker="month"
                format="YYYY-MM"
                placeholder="核查月份（默认当月）"
                allowClear
                style={{ width: 170 }}
                disabledDate={current => Boolean(current && current.isBefore(dayjs("2026-12-01"), "month"))}
                value={peopleFilters.cost_month ? dayjs(peopleFilters.cost_month) : null}
                onChange={value =>
                  onPeopleFilters({
                    ...peopleFilters,
                    cost_month: value ? value.startOf("month").format("YYYY-MM-DD") : undefined,
                  })
                }
              />
            )}
            <Button onClick={() => onAdvancedOpen(!advancedOpen)} aria-expanded={advancedOpen}>
              {advancedFilterCount ? `高级筛选（${advancedFilterCount}）` : "高级筛选"} {advancedOpen ? <UpOutlined /> : <DownOutlined />}
            </Button>
            <Button onClick={onClearFilters}>重置</Button>
          </div>
          {advancedOpen && (
            <div className="master-people-filter-advanced">
              <Select<number>
                aria-label="筛选工作地点" placeholder="工作地点" allowClear
                style={{ minWidth: 150 }} value={peopleFilters.work_location_id}
                onChange={value => onPeopleFilters({ ...peopleFilters, work_location_id: value })}
                options={state.data.filterOptions?.work_locations?.map(option => ({ value: option.id, label: option.name, code: option.code }))}
                showSearch={{ optionFilterProp: ["label", "code"] }}
                optionRender={option => `${option.label}（${option.data.code}）`}
              />
              <Select<number>
                aria-label="筛选直属经理" placeholder="直属经理" allowClear
                style={{ minWidth: 150 }} value={peopleFilters.manager_id}
                onChange={value => onPeopleFilters({ ...peopleFilters, manager_id: value })}
                options={state.data.filterOptions?.managers?.map(option => ({ value: option.id, label: option.name, code: option.code }))}
                showSearch={{ optionFilterProp: ["label", "code"] }}
                optionRender={option => option.data.code ? `${option.label}（${option.data.code}）` : option.label}
              />
              <Select<PeopleFilters["personnel_stage"]>
                aria-label="筛选人员阶段" placeholder="人员阶段" allowClear style={{ minWidth: 130 }}
                value={peopleFilters.personnel_stage}
                onChange={value => onPeopleFilters({ ...peopleFilters, personnel_stage: value })}
                options={[{ value: "INTERNSHIP", label: "实习期" }, { value: "PROBATION", label: "试用期" }, { value: "REGULAR", label: "已转正" }, { value: "REEMPLOYED", label: "劳务返聘" }, { value: "UNKNOWN", label: "待确认" }]}
              />
              <Select<PeopleFilters["onboarding_contract_status"]>
                aria-label="筛选入职合同状态" placeholder="入职合同状态" allowClear style={{ minWidth: 140 }}
                value={peopleFilters.onboarding_contract_status}
                onChange={value => onPeopleFilters({ ...peopleFilters, onboarding_contract_status: value })}
                options={[{ value: "UNSIGNED", label: "合同未签署" }]}
              />
              <DatePicker
                aria-label="入职日期起"
                placeholder="入职日期起"
                value={peopleFilters.hire_from ? dayjs(peopleFilters.hire_from) : null}
                disabledDate={current => Boolean(peopleFilters.hire_to && current && current.isAfter(dayjs(peopleFilters.hire_to), "day"))}
                onChange={value => {
                  const nextFrom = value ? value.format("YYYY-MM-DD") : undefined;
                  const nextTo = nextFrom && peopleFilters.hire_to && nextFrom > peopleFilters.hire_to ? nextFrom : peopleFilters.hire_to;
                  onPeopleFilters({ ...peopleFilters, hire_from: nextFrom, hire_to: nextTo });
                }}
              />
              <DatePicker
                aria-label="入职日期止"
                placeholder="入职日期止"
                value={peopleFilters.hire_to ? dayjs(peopleFilters.hire_to) : null}
                disabledDate={current => Boolean(peopleFilters.hire_from && current && current.isBefore(dayjs(peopleFilters.hire_from), "day"))}
                onChange={value => {
                  const nextTo = value ? value.format("YYYY-MM-DD") : undefined;
                  const nextFrom = nextTo && peopleFilters.hire_from && nextTo < peopleFilters.hire_from ? nextTo : peopleFilters.hire_from;
                  onPeopleFilters({ ...peopleFilters, hire_from: nextFrom, hire_to: nextTo });
                }}
              />
            </div>
          )}
        </section>
      ) : framedCustomers ? (
        <div role="search" aria-label="客户管理筛选" className="commercial-toolbar customer-list-toolbar">
          <ControlledSearchInput
            aria-label="搜索客户"
            placeholder="搜索客户编号、名称、全称或税号"
            value={search}
            submitOnEmptyChange
            onSearch={onSearch}
          />
          {Boolean(search) && <Button onClick={onClearFilters}>清除条件</Button>}
          {canCreateCustomer && (
            <Button className="commercial-toolbar-action" type="primary" onClick={() => { setCategory("data"); setEdit(null); }}>
              新建客户
            </Button>
          )}
        </div>
      ) : (
        <FilterPanel onClear={
          (kind === "people"
            ? Boolean(search || linkFilters.login_state || linkFilters.hr_state)
            : Boolean(search))
            ? onClearFilters
            : undefined
        }>
          <ControlledSearchInput
            aria-label={`搜索${title}`}
            placeholder={kind === "customers" ? "搜索客户编号、名称、全称或税号" : `搜索${title}编号或名称`}
            value={search}
            submitOnEmptyChange
            onSearch={onSearch}
          />
          {identityMode && (['login_state', 'hr_state'] as const).map(field => <Select key={field} aria-label={field === 'login_state' ? '通讯录关联状态' : '审批关联状态'} value={linkFilters[field]} onChange={value => onLinkFilters({ ...linkFilters, [field]: value })} style={{ minWidth: 160 }} options={[{ value: '', label: field === 'login_state' ? '全部通讯录关联状态' : '全部审批关联状态' }, ...Object.entries(linkLabels).map(([value, label]) => ({ value, label }))]} />)}
        </FilterPanel>
      ))}
      <Table<Row>
        key={kind === "customers" ? "customers" : `${identityMode}:${search}:${page}:${linkFilters.login_state}:${linkFilters.hr_state}`}
        className={isIdentityTable ? "master-people-identity-table" : undefined}
        loading={tableLoading}
        sticky={!framedCustomers}
        rowSelection={isIdentityTable && canPreviewLinks(capabilities) ? { selectedRowKeys: selected, hideSelectAll: true, fixed: true, columnWidth: IDENTITY_SELECTION_COLUMN_WIDTH, onChange: keys => setSelected(keys.map(Number)), getCheckboxProps: row => ({ disabled: !row.identity?.can_preview, 'aria-label': `选择人员 ${row.id}` }) } : undefined}
        bordered={kind !== "people"}
        onRow={navigate && (kind === 'customers' || canReadPersonDetail(capabilities)) ? row => clickableRow(() => navigate(kind === 'customers' ? withFinanceReturnTo(`/finance/customers/${row.id}`) : `/people/${row.id}`)) : undefined}
        rowKey="id"
        dataSource={state.data.items}
        scroll={{ x: kind === "customers" ? 800 : isIdentityTable ? identityScrollX : Math.max(1820, standardScrollX) }}
        locale={{ emptyText: `暂无${title}` }}
        pagination={framedCustomers ? false : {
          current: page,
          pageSize: 20,
          total: state.data.count,
          showSizeChanger: false,
          onChange: onPageChange,
        }}
        columns={isIdentityTable ? identityColumns : standardColumns}
      />
      {framedCustomers && ledgerSlot(slots?.pager, <>
        <Pagination size="small" current={page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={onPageChange} />
        <span className="erp-scroll-list-total">共 {state.data.count} 条</span>
      </>)}
      </>}
    </Shell>
  );
  return framedCustomers
    ? <SlottedScrollList title="客户管理" showTitle={false} render={renderList} />
    : renderList();
}

/** Inside the list frame the page header is the frame itself; only the body is rendered here. */
function FrameContent({ children }: { title: string; actions?: ReactNode; children: ReactNode }) {
  return <>{children}</>;
}

function CustomerDeleteButton({ row, onDeleted, deny }: { row: Row; onDeleted: () => void; deny: (error: Error) => void }) {
  const [open, setOpen] = useState(false);
  const mutation = useMutation(deny);
  return <><Button danger onClick={() => { mutation.reset(); setOpen(true); }}>删除客户</Button><Modal title="确认删除客户" open={open} okText="确认删除" cancelText="取消" okButtonProps={{ danger: true }} confirmLoading={mutation.pending} onCancel={() => { if (!mutation.pending) { mutation.reset(); setOpen(false); } }} onOk={() => void mutation.run(() => api.deleteCustomer(row.id, row.version!), () => { setOpen(false); onDeleted(); })}><p>即将删除客户“{row.name}”（{row.code}）。已有业务引用的客户不能删除。</p>{mutation.error && <Alert type="error" title={mutation.error.message} />}</Modal></>;
}
