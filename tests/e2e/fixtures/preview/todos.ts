// Read-only synthetic queues. No real employee, customer or financial data.
const names = ['多语种客服语音质量评估', '驾驶场景目标识别与复杂道路多模态数据复核', '知识库问答对精细化标注', '智能座舱多轮对话数据建设', '工业设备巡检图像分割', '跨语种检索评测与质量复核'];
export const previewOperatingCapabilities = { can_view: true, can_submit: true, can_comment: true, can_supervise: true, is_finance: false };
export const previewOperatingIssues = names.map((name, i) => ({
  id: i + 1, project_id: i + 12, project_name: name, pm_id: i % 2 + 7, pm_name: i % 2 ? '周然' : '林清',
  kind: 'OPERATING_RECONCILE', title: i % 2 ? '核对经营数据' : '提交经营周报', week_start: '2026-10-23', report_id: null,
  created_at: '2026-10-30T01:00:00Z', can_create: true, target_url: '/projects/12',
  issues: i % 2 ? [{ code: 'output:failed', message: '最近产出同步未成功，请检查来源配置并重新同步' }, { code: 'cost:missing', message: '岗位成本标准未配置，请核对对应业务月的岗位成本' }, { code: 'external:unknown', message: '外部人员类别未识别，请核对来源表中的人员类别' }] : [{ code: 'report:unsubmitted', message: '该业务周尚未提交经营周报，当前使用来源数据自动预览' }],
}));
export const previewTodoWorkItems = [
  { id: 1, project_id: 12, project_code: 'MC2026100012', project_name: names[0], kind: 'STARTUP_OUTPUT', title: '提交产出表链接', status: 'OPEN', created_at: '2026-10-30T01:00:00Z', completed_at: null, target_url: '/projects/12/startup/OUTPUT' },
  { id: 2, project_id: 13, project_code: 'MC2026100013', project_name: names[1], kind: 'STARTUP_MANAGEMENT', title: '提交管理表链接', status: 'OPEN', created_at: '2026-10-29T01:00:00Z', completed_at: null, target_url: '/projects/12/startup/MANAGEMENT' },
  { id: 3, project_id: 14, project_code: 'MC2026100014', project_name: names[2], kind: 'ACCEPTANCE_BILLING_FINANCE', title: '验收开票', status: 'OPEN', created_at: '2026-10-28T01:00:00Z', completed_at: null, target_url: '/invoices?billing_request_id=5', acceptance_task: true, customer_id: 1, total_amount: '12000.00', current_target_total_amount: '12000.00', member_count: 1, members: [{ billing_request_id: 5, batch_id: 8, project_code: 'MC2026100014', project_name: names[2], acceptance_no: 'SAMPLE-ACCEPT-001', amount: '12000.00', current_target_amount: '12000.00', customer_name: '远川智能', customer_full_name: '合成客户有限公司', taxpayer_id: 'SAMPLE-TAX', invoice_project_name: '数据服务', tax_classification_code: 'SAMPLE-001', invoice_serial_number: 'SAMPLE-INVOICE', invoice_type: '普通发票', is_tax_inclusive: true, ocr_remark: '', quantity: '600.00', unit_price: '20.00', tax_rate: '6.00', pm_name: '林清', status: 'PENDING' }] },
];
export const previewTodoResponses: Record<string, unknown> = {
  '/api/v1/annotation-projects/operations/capabilities': previewOperatingCapabilities,
  '/api/v1/annotation-projects/operations/issues': { count: previewOperatingIssues.length, items: previewOperatingIssues },
  '/api/v1/annotation-projects/operations/managers': { items: [{ pm_id: 7, pm_name: '林清' }, { pm_id: 8, pm_name: '周然' }] },
  '/api/v1/approvals/project-manager-todos': { count: 2, items: [
    { id: 'application:1', task_id: null, pm_id: 7, pm_name: '林清', title: '待提交立项 · 多语种客服语音质量评估', type: 'PROJECT_INITIATION', source: 'APPLICATION', owner_basis: 'ORIGINAL_CREATOR', status: 'EDITING', created_at: '2026-10-30T01:00:00Z', can_review: false },
    { id: 'work:2', task_id: null, pm_id: 8, pm_name: '周然', title: '提交产出表链接', type: 'STARTUP_OUTPUT', source: 'WORK_ITEM', owner_basis: 'ASSIGNEE', status: 'OPEN', created_at: '2026-10-29T01:00:00Z', can_review: false },
  ] },
  '/api/v1/annotation-projects/project-work-items': { count: previewTodoWorkItems.length, items: previewTodoWorkItems },
  '/api/v1/annotation-projects/project-signing-todos': { count: 1, items: [{ id: 1, project_id: 12, project_code: 'MC2026100012', project_name: names[0], customer_name: '远川智能', pm_name: '林清', status: 'OPEN', created_at: '2026-10-30T01:00:00Z', target_url: '/projects/12/signing' }] },
};
