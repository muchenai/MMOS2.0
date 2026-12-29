import type { AppBreadcrumbItem, NavigationItem } from "@mmos/ui";
import { projectStages } from "../features/projects/projectStages";
import { normalizePath } from "./router";
import { isRetiredAttendancePath } from "../features/attendance-month/navigation";
import { requirementSection } from "../features/projects/requirementSections";
import { financeApprovalNavigationSection, financeApprovalSectionPath } from "../features/finance-approvals/presentation";
import { activeApprovalDetailPath, approvalDetailTitle, canonicalApprovalPath, HR_APPROVAL_ROOT, HR_APPROVAL_TYPES, isApprovalCategoryPath, LEGACY_ONBOARDING_APPROVAL } from '../features/hr/approvalSections';

const detailLabels: Record<string, string> = {
  projects: "项目详情", requirements: "需求详情", applications: "立项申请详情",
  trials: "试标详情", todos: "待办详情", quotations: "报价详情",
  "recruitment-requests": "招聘提报详情",
  people: '人员详情', 'external-people': '外部人员详情', 'hr-approvals': '人事审批详情', 'personnel-changes': '人事异动详情',
};

/** Canonical page ancestry, independent of visit history and menu-only groups. */
export function buildBreadcrumbs(
  path: string,
  title: string,
  navigation: NavigationItem[],
  search = "",
  options?: { unifiedDirectInitiation?: boolean; loading?: boolean },
): AppBreadcrumbItem[] {
  const root: AppBreadcrumbItem = { label: title, href: "/" };
  const labels = new Map<string, string>([
    ["/", "工作台"], ["/account", "我的账号"], ["/settings", "我的设置"], ["/todos", "待办中心"],
  ]);
  const collect = (items: NavigationItem[]) => {
    for (const item of items) {
      if (item.key === 'hr-personnel-changes' || (item.key.startsWith("/") && (!item.children || item.key === '/hr-approvals' || item.key === '/finance/approvals'))) labels.set(item.key, item.label);
      if (item.children) collect(item.children);
    }
  };
  collect(navigation);
  const rawPath = path.replace(/\/$/, "") || "/";
  const currentPath = normalizePath(path);
  if (currentPath === "/cli/devices") return [root, { label: "我的账号", href: "/account" }, { label: "我的 CLI 委托" }];
  if (currentPath === "/cli/files") return [root, { label: "我的账号", href: "/account" }, { label: "我的 CLI 文件清理" }];
  if (currentPath === "/cli/authorize") return [root, { label: "我的账号", href: "/account" }, { label: "CLI 设备授权" }];
  if (/^\/cli\/plans\/[^/]+$/.test(currentPath)) return [root, { label: "我的账号", href: "/account" }, { label: "CLI 计划确认" }];
  if (currentPath === "/workbench/cash") return labels.has(currentPath) ? [root, { label: "财务" }, { label: "日记账" }] : [root, { label: "页面不存在或无权访问" }];
  if (currentPath.startsWith('/workbench')) return [root, { label: '工作台', href: '/' }, ...(currentPath === '/workbench/sources' ? [{ label: '经营数据配置' }] : currentPath.startsWith('/workbench/reports/') ? [{ label: '经营周报详情' }] : /^\/workbench\/projects\/\d+\/weeks\//.test(currentPath) ? [{ label: '未提交周报预览' }] : [])];
  const currentLabel = labels.get(currentPath) ?? labels.get(rawPath);
  if (currentPath === '/company-calendar' && currentLabel) return [root, { label: '组织管理' }, { label: currentLabel }];
  if (currentPath === '/position-costs' && currentLabel) return [root, { label: '财务' }, { label: currentLabel }];
  if (
    currentPath.startsWith('/payroll/') &&
    currentLabel
  ) {
    return [root, { label: '薪资管理' }, { label: currentLabel }];
  }
  const canonicalApproval = canonicalApprovalPath(currentPath);
  const approvalLabel = currentPath === LEGACY_ONBOARDING_APPROVAL ? (currentLabel ?? '入职办理')
    : isApprovalCategoryPath(currentPath) ? currentLabel
    : canonicalApproval !== currentPath ? currentLabel : undefined;
  if (approvalLabel && labels.has(HR_APPROVAL_ROOT)) {
    return [root, { label: '人事审批' }, { label: approvalLabel }];
  }
  if (currentPath === HR_APPROVAL_TYPES) return [root, { label: '页面不存在或无权访问' }];
  if (labels.has("/output-attendance")) {
    const parent: AppBreadcrumbItem = { label: "产出出勤", href: currentPath.startsWith("/attendance/") ? `/attendance${search}` : "/outputs" };
    if (currentPath === "/outputs" || currentPath === "/attendance" || isRetiredAttendancePath(currentPath)) return [root, { label: "产出出勤" }];
    if (/^\/attendance\/month-changes\/\d+$/.test(currentPath)) return [root, parent, { label: "提报详情" }];
    const project = /^\/outputs\/projects\/(\d+)(\/people\/[^/]+)?$/.exec(currentPath);
    if (project) return [root, parent, ...(project[2]
      ? [{ label: "项目产出", href: `/outputs/projects/${project[1]}` }, { label: "人员历史" }]
      : [{ label: "项目产出" }])];
    if (/^\/outputs\/jobs\/\d+$/.test(currentPath)) return [root, parent, { label: "同步任务" }];
  }
  const requirementTab = requirementSection(currentPath);
  if (requirementTab?.status && labels.has("/requirements")) {
    return [root, { label: "需求列表", href: "/requirements" }, { label: requirementTab.label }];
  }
  if (/^\/finance\/approvals(?:\/|$)/.test(currentPath) && labels.has("/finance/approvals")) {
    // Accounts with project payment and an unclassified record list see the list as its own "审批记录" child;
    // there the bare path is that list, not the project-payment landing used by the grouped menu.
    const recordList = labels.get("/finance/approvals") === "审批记录";
    const candidate = recordList && currentPath === "/finance/approvals" ? undefined : financeApprovalNavigationSection(currentPath);
    const section = candidate && labels.has(financeApprovalSectionPath(candidate.type)) ? candidate : undefined;
    const detail = currentPath.includes("/records/");
    const child = section ? { label: section.label, href: financeApprovalSectionPath(section.type) } : recordList ? { label: "审批记录", href: "/finance/approvals" } : undefined;
    return [root, { label: "财务" }, { label: "审批与付款", href: "/finance/approvals" }, ...(child ? [{ label: child.label, ...(detail ? { href: child.href } : {}) }] : []), ...(detail ? [{ label: "审批详情" }] : [])];
  }
  if (/^\/finance\/customers\/\d+$/.test(currentPath) && labels.has("/finance/customers")) {
    return [root, { label: labels.get("/finance/customers")!, href: "/finance/customers" }, { label: "客户详情" }];
  }
  if (/^\/invoices\/requests\/[1-9]\d*$/.test(currentPath) && labels.has("/invoices")) return [root, { label: "财务" }, { label: labels.get("/invoices")!, href: "/invoices?invoice_tab=matters" }, { label: "开票申请详情" }];
  const billingApplication = /^\/(finance\/)?billing-applications\/[1-9]\d*$/.exec(currentPath);
  if (billingApplication) {
    const parent = billingApplication[1] ? "/invoices" : "/billing-applications";
    if (labels.has(parent)) return [root, { label: labels.get(parent)!, href: parent }, { label: "开票申请详情" }];
  }
  const financialRecord = /^\/(invoices|receipts)\/[1-9]\d*$/.exec(currentPath);
  if (financialRecord && labels.has(`/${financialRecord[1]}`)) return [root, { label: "财务" }, { label: labels.get(`/${financialRecord[1]}`)!, href: `/${financialRecord[1]}` }, { label: financialRecord[1] === "invoices" ? "发票详情" : "回款详情" }];
  if (currentPath === "/permissions" && labels.has("/permissions") && new URLSearchParams(search).get("view") === "role-config") {
    return [root, { label: labels.get("/permissions")!, href: "/permissions?tab=roles" }, { label: "角色配置" }];
  }
  if (currentPath === "/directory-sync" && labels.has("/directory-sync")) {
    const syncSection = new URLSearchParams(search).get("section");
    if (syncSection === "records") {
      return [root, { label: labels.get("/directory-sync")!, href: "/directory-sync" }, { label: "同步记录" }];
    }
    if (syncSection === "settings") {
      return [root, { label: labels.get("/directory-sync")!, href: "/directory-sync" }, { label: "同步配置" }];
    }
  }
  if (currentLabel) return [root, { label: currentLabel }];
  // 人事变动是菜单分组（key 非路由路径），列表与详情要单独补上父级标题。
  if (currentPath === "/personnel-changes" && labels.has("hr-personnel-changes")) {
    return [root, { label: labels.get("hr-personnel-changes")! }];
  }
  if (/^\/personnel-changes\/\d+$/.test(currentPath) && labels.has("hr-personnel-changes")) {
    return [root, { label: labels.get("hr-personnel-changes")! }, { label: detailLabels["personnel-changes"] }];
  }
  if (/^\/hr\/candidates\/[1-9]\d*$/.test(currentPath) && labels.has("/hr/candidates")) {
    return [root, { label: "候选人库", href: "/hr/candidates" }, { label: "候选人详情" }];
  }
  if (/^\/hr\/onboarding\/[1-9]\d*$/.test(currentPath) && labels.has("/hr/onboarding")) {
    return [root, { label: labels.get("/hr/onboarding")!, href: "/hr/onboarding" }, { label: "入职办理" }];
  }
  const group = /^\/(acceptance-groups|finance-groups)\/\d+$/.exec(currentPath);
  if (group) {
    const parent = group[1] === "finance-groups" ? "/invoices" : "/acceptances";
    if (labels.has(parent)) return [
      root, { label: labels.get(parent)!, href: parent },
      { label: group[1] === "finance-groups" ? "合并开票申请" : "合并验收详情" },
    ];
  }
  if (
    (currentPath === "/applications/new" ||
      (options?.unifiedDirectInitiation && currentPath === "/projects/new")) &&
    labels.has("/applications")
  ) {
    return [root, { label: labels.get("/applications")!, href: "/applications" }, { label: "直接立项" }];
  }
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
  const detail = /^\/(projects|requirements|applications|trials|todos|quotations|recruitment-requests|people|hr-approvals|personnel-changes|external-people)\/([^/]+)$/.exec(currentPath);
  const amendment = /^\/quotations\/(\d+)\/(amend|adjustments|amendments\/\d+)$/.exec(currentPath);
  if (amendment && labels.has("/quotations")) return [root, { label: labels.get("/quotations")!, href: "/quotations" }, { label: "报价详情", href: `/quotations/${amendment[1]}` }, { label: amendment[2] === "amend" ? "修改报价" : amendment[2] === "adjustments" ? "报价财务差额" : "报价修改记录" }];
  if (/^\/quotations\/\d+\/edit$/.test(currentPath) && labels.has("/quotations")) {
    return [root, { label: labels.get("/quotations")!, href: "/quotations" }, { label: "项目报价" }];
  }
  if (detail && (detail[1] === 'hr-approvals' || /^\d+$/.test(detail[2])) && labels.has(`/${detail[1]}`)) {
    if (detail[1] === 'hr-approvals') {
      let decodedCode = detail[2];
      try {
        decodedCode = decodeURIComponent(detail[2]);
      } catch {
        // 保留原始片段
      }
      const activePath = activeApprovalDetailPath(decodedCode);
      const activeLabel = activePath ? labels.get(activePath) : undefined;
      const leafLabel = activePath ? approvalDetailTitle(activePath) : '人事审批详情';
      return activePath && activeLabel
        ? [root, { label: '人事审批' }, { label: activeLabel, href: activePath }, { label: leafLabel }]
        : [root, { label: labels.get('/hr-approvals')!, href: '/hr-approvals' }, { label: leafLabel }];
    }
    return [root, { label: labels.get(`/${detail[1]}`)!, href: `/${detail[1]}` }, { label: detailLabels[detail[1]] }];
  }
  const quoteHistory = /^\/quotations\/(\d+)\/history\/(\d+)$/.exec(currentPath);
  if (quoteHistory && labels.has("/quotations")) {
    return [root, { label: labels.get("/quotations")!, href: "/quotations" },
      { label: "报价详情", href: `/quotations/${quoteHistory[1]}` }, { label: "历史报价" }];
  }
  const startup = /^\/projects\/(\d+)\/startup\/(MANAGEMENT|OUTPUT)$/.exec(currentPath);
  if (startup && labels.has("/projects")) return [root, { label: labels.get("/projects")!, href: "/projects" },
    { label: "项目详情", href: `/projects/${startup[1]}` }, { label: startup[2] === "MANAGEMENT" ? "提交项目管理文档链接" : "提交产出表链接" }];
  const projectFinanceRecord = /^\/projects\/(\d+)\/finance\/(invoices|receipts|requests|groups|applications)\/\d+$/.exec(currentPath);
  if (projectFinanceRecord) return [root, { label: "项目主库", href: "/projects" }, { label: "项目详情", href: `/projects/${projectFinanceRecord[1]}` }, { label: "开票与回款", href: `/projects/${projectFinanceRecord[1]}/finance` }, { label: "项目单据详情" }];
  const section = /^\/projects\/(\d+)\/(stages|acceptances|finance|history|signing|pricing|personnel|external-metrics)$/.exec(currentPath);
  if (section?.[2] === "pricing" && !labels.has("/projects")) return [root, { label: "工作台", href: "/" }, { label: "项目计费参数" }];
  if (section?.[2] === "external-metrics" && !labels.has("/projects") && labels.has("/external-people")) {
    return [root, { label: labels.get("/external-people")!, href: "/external-people" }, { label: "产量" }];
  }
  if (section && labels.has("/projects")) {
    const sectionLabels: Record<string, string> = { stages: "概况", acceptances: "阶段验收", finance: "开票与回款", history: "变更记录", signing: "客户标识与签单", pricing: "规则与经营", personnel: "项目人员", "external-metrics": "产量" };
    return [root, { label: labels.get("/projects")!, href: "/projects" },
      { label: "项目详情", href: `/projects/${section[1]}` }, { label: sectionLabels[section[2]] }];
  }
  const stage = /^\/projects\/(\d+)\/stages\/([a-z]+)$/.exec(currentPath);
  const stageDefinition = projectStages.find((item) => item.key === stage?.[2]);
  if (stage && stageDefinition && labels.has("/projects")) {
    return [root, { label: labels.get("/projects")!, href: "/projects" },
      { label: "项目详情", href: `/projects/${stage[1]}` }, { label: stageDefinition.label }];
  }
  if (options?.loading) {
    if (currentPath === HR_APPROVAL_ROOT || currentPath.startsWith(`${HR_APPROVAL_ROOT}/`)) {
      return [root, { label: "人事审批" }];
    }
    return [root];
  }
  return [root, { label: "页面不存在或无权访问" }];
}
