import type { components } from '@mmos/api-client';

export type DeviceInfo = components['schemas']['DeviceInfo'];
export type GrantInfo = components['schemas']['GrantInfo'];
export const scopeLabels: Record<string, string> = {
  'requirement:unpublish': '下架需求',
  'application:direct-initiate': '直接立项',
  'project:reassign': '改派项目经理',
  'project:void': '作废项目',
  'trial:result': '登记试标结果',
  'acceptance:confirm': '确认客户验收',
  'acceptance:customer-return': '登记客户退回验收',
  'acceptance:void': '作废验收',
  'settlement:billing-request:complete-zero': '完成单项零额开票',
  'project:delivery:establish': '建立交付',
  'project:delivery:start': '启动交付',
  'project:delivery:final-review': '提交终验',
  'project:delivery:reopen': '重新打开交付',
  'project:delivery:settle': '进入结算',
  'project:delivery:close': '关闭项目',
  'project:delivery:update-plan': '更新交付计划',
  'project:delivery:pause': '暂停项目',
  'project:delivery:resume': '恢复项目',
  'project:delivery:confirm-operating': '确认项目运营',
  'project:delivery:stage-deliver': '阶段交付（未开放）',
  'project:delivery:final-deliver': '最终交付（未开放）',
  'settlement:receipt:create': '旧回款登记（已停用）',
  'settlement:receipt:allocate': '旧回款分配（已停用）',
  'settlement:receipt:reverse': '回款冲销（未开放）',
  'settlement:allocation:reverse': '分配冲销（未开放）',
  'settlement:invoice:create': '创建旧版项目发票',
  'settlement:group-invoice:create': '创建验收组发票',
  'settlement:invoice:reverse': '冲销发票',
  'settlement:invoice:register-receipt': '登记累计回款',
  'settlement:income:create': '登记实际收入',
  'settlement:income:allocate': '追加收入分配',
  'settlement:group:complete-zero': '完成全组零额开票',
  'approval:application:approve': '通过立项审批',
  'approval:application:return': '退回立项审批',
  'approval:quotation:approve': '通过报价审批',
  'approval:quotation:return': '退回报价审批',
  'approval:acceptance:approve': '通过验收审批',
  'approval:acceptance:return': '退回验收审批',
  'file:write': '上传项目受控文件',
  'requirement:write': '创建和修改需求、承接需求',
  'requirement:submit': '提交需求',
  'application:write': '修改和撤回立项申请',
  'application:submit': '提交立项申请',
  'quotation:write': '创建和修改报价',
  'quotation:submit': '提交报价',
  'acceptance:write': '创建、修改和撤回验收',
  'acceptance:submit': '提交验收',
  'project:write': '修改项目基础资料和进展',
  'project:read': '读取项目', 'quotation:read': '读取报价',
  'requirement:read': '读取需求',
  'application:read': '读取立项申请',
  'trial:read': '读取试标',
  'acceptance:read': '读取验收',
  'settlement:read': '读取结算',
  'approval:read': '读取审批待办',
  'file:read': '下载受控文件',
};
export function cliFailure(value: unknown): string {
  if (value && typeof value === 'object' && 'error' in value) {
    const error = value.error;
    if (error && typeof error === 'object' && 'code' in error &&
        typeof error.code === 'string' && /^[A-Z_]{1,60}$/.test(error.code)) return error.code;
  }
  return 'REQUEST_FAILED';
}
