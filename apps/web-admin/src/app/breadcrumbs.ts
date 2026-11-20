import type { AppBreadcrumbItem, NavigationItem } from "@mmos/ui";
import { legacyProjectPaymentPath } from '../features/part-time-settlements/paths';
import { projectStages } from "../features/projects/projectStages";
import { normalizePath } from "./router";
import { requirementSection } from "../features/projects/requirementSections";
import { financeApprovalNavigationSection, financeApprovalSectionPath } from "../features/finance-approvals/presentation";
import { HR_APPROVAL_ROOT, HR_APPROVAL_TYPES, isApprovalCategoryPath, LEGACY_ONBOARDING_APPROVAL } from '../features/hr/approvalSections';

const detailLabels: Record<string, string> = {
  projects: "项目详情", requirements: "需求详情", applications: "立项申请详情",
  trials: "试标详情", todos: "待办详情", quotations: "报价详情",
  "recruitment-requests": "招聘提报详情",
  people: '人员详情', 'external-people': '外部人员详情', 'hr-approvals': '人事审批详情', 'personnel-changes': '人事异动详情',
};

/** Canonical page ancestry, independent of visit history and menu-only groups. */
export function buildBreadcrumbs(path: string, title: string, navigation: NavigationItem[]): AppBreadcrumbItem[] {
  const root: AppBreadcrumbItem = { label: title, href: "/" };
  const labels = new Map<string, string>([
    ["/cli/authorize", "CLI 设备授权"], ["/cli/devices", "我的 CLI 委托"], ["/cli/files", "我的 CLI 文件清理"],
    ["/", "工作台"], ["/account", "我的账号"], ["/settings", "我的设置"], ["/todos", "待办中心"],
  ]);
  const collect = (items: NavigationItem[]) => {
    for (const item of items) {
      if (item.key.startsWith("/") && (!item.children || item.key === '/hr-approvals' || item.key === '/finance/approvals')) labels.set(item.key, item.label);
      if (item.children) collect(item.children);
    }
  };
  collect(navigation);
  const normalized = normalizePath(path);
  const currentPath = legacyProjectPaymentPath(normalized) ?? normalized;
  if (currentPath === '/project-people' || currentPath === '/project-intern-pool') return labels.has(currentPath) ? [root,{label:'项目'},{label:labels.get(currentPath)!}] : [root,{label:'页面不存在或无权访问'}];
  if (currentPath === '/finance/banking') return labels.has(currentPath) ? [root, { label: '财务' }, { label: '银行管理' }] : [root, { label: '页面不存在或无权访问' }];
  if (currentPath === "/workbench/cash") return labels.has(currentPath) ? [root, { label: "财务" }, { label: "日记账" }] : [root, { label: "页面不存在或无权访问" }];
  if (currentPath.startsWith('/workbench')) return [root, { label: '工作台', href: '/' }, ...(currentPath === '/workbench/sources' ? [{ label: '经营数据配置' }] : currentPath.startsWith('/workbench/reports/') ? [{ label: '经营周报详情' }] : /^\/workbench\/projects\/\d+\/weeks\//.test(currentPath) ? [{ label: '未提交周报预览' }] : [])];
  if (/^\/cli\/plans\/[^/]+$/.test(currentPath)) return [root, { label: '我的账号', href: '/account' }, { label: 'CLI 计划确认' }];
  const currentLabel = labels.get(currentPath);
  if (currentPath === '/company-calendar' && currentLabel) return [root, { label: '组织管理' }, { label: currentLabel }];
  if (currentPath === '/position-costs' && currentLabel) return [root, { label: '财务' }, { label: currentLabel }];
  const approvalLabel = currentPath === LEGACY_ONBOARDING_APPROVAL ? '入职办理'
    : isApprovalCategoryPath(currentPath) ? currentLabel : undefined;
  if (approvalLabel && labels.has(HR_APPROVAL_ROOT)) {
    return [root, { label: '人事审批', href: HR_APPROVAL_ROOT }, { label: approvalLabel }];
  }
  if (currentPath === HR_APPROVAL_TYPES) return [root, { label: '页面不存在或无权访问' }];
  if (labels.has("/output-attendance")) {
    const parent: AppBreadcrumbItem = { label: "产出出勤", href: currentPath.startsWith("/attendance/") ? "/attendance" : "/outputs" };
    if (currentPath === "/outputs" || currentPath === "/attendance") return [root, { label: "产出出勤" }];
    if (currentPath === "/attendance/batches") return [root, parent, { label: "整表批次" }];
    if (/^\/attendance\/batches\/\d+$/.test(currentPath)) return [root, parent, { label: "整表批次", href: "/attendance/batches" }, { label: "整表批次详情" }];
    if (/^\/attendance\/month-changes\/\d+$/.test(currentPath)) return [root, parent, { label: "月度变更详情" }];
    if (currentPath.startsWith("/attendance/projects")) return [root, parent, { label: "项目工作台" }];
    if (/^\/attendance\/submissions\/\d+$/.test(currentPath)) return [root, parent, { label: "提报详情" }];
    const project = /^\/outputs\/projects\/(\d+)(\/people\/[^/]+)?$/.exec(currentPath);
    if (project) return [root, parent, ...(project[2]
      ? [{ label: "项目产出", href: `/outputs/projects/${project[1]}` }, { label: "人员历史" }]
      : [{ label: "项目产出" }])];
    if (/^\/outputs\/jobs\/\d+$/.test(currentPath)) return [root, parent, { label: "同步任务" }];
  }
  if (/^\/attendance\/submissions\/\d+$/.test(currentPath) && labels.has('/attendance')) return [root, {label:'项目出勤',href:'/attendance'}, {label:'提报详情'}];
  const requirementTab = requirementSection(currentPath);
  if (requirementTab?.status && labels.has("/requirements")) {
    return [root, { label: "需求列表", href: "/requirements" }, { label: requirementTab.label }];
  }
  if (/^\/finance\/approvals(?:\/|$)/.test(currentPath) && labels.has("/finance/approvals")) {
    const candidate = financeApprovalNavigationSection(currentPath);
    const section = candidate && labels.has(financeApprovalSectionPath(candidate.type)) ? candidate : undefined;
    const detail = currentPath.includes("/records/");
    return [root, { label: "财务" }, { label: "财务审批", href: "/finance/approvals" }, ...(section ? [{ label: section.label, ...(detail ? { href: financeApprovalSectionPath(section.type) } : {}) }] : []), ...(detail ? [{ label: "审批详情" }] : [])];
  }
  if (/^\/finance\/customers\/\d+$/.test(currentPath) && labels.has("/finance/customers")) {
    return [root, { label: labels.get("/finance/customers")!, href: "/finance/customers" }, { label: "客户详情" }];
  }
  if (/^\/invoices\/requests\/[1-9]\d*$/.test(currentPath) && labels.has("/invoices")) return [root, { label: "财务" }, { label: labels.get("/invoices")!, href: "/invoices?invoice_tab=requests" }, { label: "开票事项详情" }];
  const billingApplication = /^\/(finance\/)?billing-applications\/[1-9]\d*$/.exec(currentPath);
  if (billingApplication) {
    const parent = billingApplication[1] ? "/invoices" : "/acceptances";
    if (labels.has(parent)) return [root, { label: labels.get(parent)!, href: parent }, { label: "开票申请详情" }];
  }
  const financialRecord = /^\/(invoices|receipts)\/[1-9]\d*$/.exec(currentPath);
  if (financialRecord && labels.has(`/${financialRecord[1]}`)) return [root, { label: "财务" }, { label: labels.get(`/${financialRecord[1]}`)!, href: `/${financialRecord[1]}` }, { label: financialRecord[1] === "invoices" ? "发票详情" : "收款详情" }];
  if (currentLabel) return [root, { label: currentLabel }];
  const group = /^\/(acceptance-groups|finance-groups)\/\d+$/.exec(currentPath);
  if (group) {
    const parent = group[1] === "finance-groups" ? "/invoices" : "/acceptances";
    if (labels.has(parent)) return [
      root, { label: labels.get(parent)!, href: parent },
      { label: group[1] === "finance-groups" ? "合并开票事项" : "合并验收详情" },
    ];
  }
  if (currentPath === "/projects/historical-import" && labels.has("/projects")) return [root, { label: labels.get("/projects")!, href: "/projects" }, { label: "历史项目导入" }];
  if (/^\/applications\/(?:pmo\/)?subprojects\/new(?:\/parent\/\d+)?$/.test(currentPath) && labels.has("/applications")) return [root, { label: "立项申请", href: "/applications" }, { label: "子项目立项" }];

  if (labels.has('/outputs')) {
    const outputParent: AppBreadcrumbItem = { label: labels.get('/outputs')!, href: '/outputs' };
    const outputPerson = /^\/outputs\/projects\/(\d+)\/people\/[^/]+$/.exec(currentPath);
    if (outputPerson) return [root, outputParent, { label: '项目产出', href: `/outputs/projects/${outputPerson[1]}` }, { label: '人员历史' }];
    if (/^\/outputs\/projects\/\d+$/.test(currentPath)) return [root, outputParent, { label: '项目产出' }];
    if (/^\/outputs\/jobs\/\d+$/.test(currentPath)) return [root, outputParent, { label: '同步任务' }];
  }

  const creation = /^\/(projects|requirements)\/new$/.exec(currentPath);
  if (creation && labels.has(`/${creation[1]}`)) {
    return [root, { label: labels.get(`/${creation[1]}`)!, href: `/${creation[1]}` },
      { label: creation[1] === "projects" ? "创建项目" : "创建需求" }];
  }
  if (currentPath === "/requirements/new") return [root, { label: "创建需求" }];
  const detail = /^\/(projects|requirements|applications|trials|todos|quotations|recruitment-requests|people|hr-approvals|personnel-changes)\/([^/]+)$/.exec(currentPath);
  const amendment = /^\/quotations\/(\d+)\/(amend|adjustments|amendments\/\d+)$/.exec(currentPath);
  if (amendment && labels.has("/quotations")) return [root, { label: labels.get("/quotations")!, href: "/quotations" }, { label: "报价详情", href: `/quotations/${amendment[1]}` }, { label: amendment[2] === "amend" ? "修改报价" : amendment[2] === "adjustments" ? "报价财务差额" : "报价修改记录" }];
  if (/^\/quotations\/\d+\/edit$/.test(currentPath) && labels.has("/quotations")) {
    return [root, { label: labels.get("/quotations")!, href: "/quotations" }, { label: "项目报价" }];
  }
  if (detail && (detail[1] === 'hr-approvals' || /^\d+$/.test(detail[2]))) {
    const parent = detail[1] === 'personnel-changes' ? '/people' : `/${detail[1]}`;
    const parentLabel = labels.get(parent);
    if (parentLabel) return [root, { label: parentLabel, href: parent }, { label: detailLabels[detail[1]] }];
  }
  const quoteHistory = /^\/quotations\/(\d+)\/history\/(\d+)$/.exec(currentPath);
  if (quoteHistory && labels.has("/quotations")) {
    return [root, { label: labels.get("/quotations")!, href: "/quotations" },
      { label: "报价详情", href: `/quotations/${quoteHistory[1]}` }, { label: "历史报价" }];
  }
  const startup = /^\/projects\/(\d+)\/startup\/(MANAGEMENT|OUTPUT)$/.exec(currentPath);
  if (startup && labels.has("/projects")) return [root, { label: labels.get("/projects")!, href: "/projects" },
    { label: "项目详情", href: `/projects/${startup[1]}` }, { label: startup[2] === "MANAGEMENT" ? "提交项目管理表链接" : "提交产出表链接" }];
  const projectFinanceRecord = /^\/projects\/(\d+)\/finance\/(invoices|receipts|requests|groups|applications)\/\d+$/.exec(currentPath);
  if (projectFinanceRecord) return [root, { label: "项目主库", href: "/projects" }, { label: "项目详情", href: `/projects/${projectFinanceRecord[1]}` }, { label: "开票与回款", href: `/projects/${projectFinanceRecord[1]}/finance` }, { label: "项目单据详情" }];
  const projectRecruitment = /^\/projects\/(\d+)\/recruitment\/(\d+)$/.exec(currentPath);
  if (projectRecruitment) return [root, { label: "项目主库", href: "/projects" }, { label: "项目详情", href: `/projects/${projectRecruitment[1]}` }, { label: "招聘提报详情" }];
  const section = /^\/projects\/(\d+)\/(stages|acceptances|finance|history|signing|pricing)$/.exec(currentPath);
  if (section?.[2] === "pricing" && !labels.has("/projects")) return [root, { label: "工作台", href: "/" }, { label: "项目计费参数" }];
  if (section && labels.has("/projects")) {
    const sectionLabels: Record<string, string> = { stages: "概况", acceptances: "分期验收", finance: "开票与回款", history: "变更记录", signing: "客户标识与签单", pricing: "规则与经营" };
    return [root, { label: labels.get("/projects")!, href: "/projects" },
      { label: "项目详情", href: `/projects/${section[1]}` }, { label: sectionLabels[section[2]] }];
  }
  const stage = /^\/projects\/(\d+)\/stages\/([a-z]+)$/.exec(currentPath);
  const stageDefinition = projectStages.find((item) => item.key === stage?.[2]);
  if (stage && stageDefinition && labels.has("/projects")) {
    return [root, { label: labels.get("/projects")!, href: "/projects" },
      { label: "项目详情", href: `/projects/${stage[1]}` }, { label: stageDefinition.label }];
  }
  return [root, { label: "页面不存在或无权访问" }];
}
