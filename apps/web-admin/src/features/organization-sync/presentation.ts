export const SYNC_CENTER_VIEW_CHANGED_EVENT = 'mmos:directory-sync-view-changed';

const HEX_HASH_RE = /^[0-9a-f]{12,}$/i;
const FEISHU_PREFIX_ID_RE = /^(?:ou|on|od|cli)_[a-z0-9_-]{8,}$/i;
const OPAQUE_TOKEN_RE = /^[a-z0-9_-]{15,}$/i;

export function isOpaqueTenantKey(value?: string | null, tenantKey?: string | null): boolean {
  const trimmed = value?.trim() ?? '';
  if (!trimmed) return true;
  if (tenantKey && trimmed === tenantKey.trim()) return true;
  return HEX_HASH_RE.test(trimmed);
}

export function formatSyncSourceName(row: {
  company_name?: string | null;
  tenant_name?: string | null;
  tenant_key?: string | null;
}): string {
  const company = row.company_name?.trim() ?? '';
  const readableTenant = !isOpaqueTenantKey(row.tenant_name, row.tenant_key)
    ? row.tenant_name!.trim()
    : '飞书花名册';
  return company ? `${company} · ${readableTenant}` : readableTenant;
}

export function formatFallbackSourceName(tenantKey?: string | null): string {
  return !isOpaqueTenantKey(tenantKey) ? tenantKey!.trim() : '飞书花名册';
}

export function maskExternalIdentifier(value?: string | null): string {
  const trimmed = value?.trim() ?? '';
  if (!trimmed) return '—';
  if (FEISHU_PREFIX_ID_RE.test(trimmed) || OPAQUE_TOKEN_RE.test(trimmed)) {
    const prefixLength = Math.min(7, Math.max(4, trimmed.length - 6));
    return `${trimmed.slice(0, prefixLength)}***${trimmed.slice(-4)}`;
  }
  return trimmed;
}

export type SyncProblemInfo = {
  label: string;
  field: string;
  detail: string;
};

const SYNC_PROBLEM_MAP: Record<string, SyncProblemInfo> = {
  employee_no_missing: {
    label: '缺少工号',
    field: '员工编号',
    detail: '飞书通讯录未填写该员工的员工编号，请先在飞书补齐工号后重新生成预览。',
  },
  employee_no_duplicate: {
    label: '工号重复',
    field: '员工编号',
    detail: '飞书通讯录中存在多名人员共用同一工号，请先在飞书修正重复工号后重新生成预览。',
  },
  identity_conflict: {
    label: '身份冲突',
    field: '工号 / 飞书身份',
    detail: '飞书账号与主库已绑定的工号或飞书身份不一致，请核对人员主库身份关联后再处理。',
  },
  person_mapping_required: {
    label: '人员待关联',
    field: '人员主库映射',
    detail: '主库中已存在同工号人员但尚未建立飞书映射，请前往「人员主库 → 身份关联预检」确认关联后重新预览。',
  },
  department_mapping_required: {
    label: '部门待关联',
    field: '所属部门',
    detail: '飞书所属部门尚未与主库部门建立映射，请先在「配置 → 目录映射 → 部门映射」完成关联后重新预览。',
  },
  parent_mapping_required: {
    label: '上级部门待关联',
    field: '上级部门',
    detail: '该部门在飞书中的上级部门尚未关联到主库组织架构，请先在「配置 → 目录映射 → 部门映射」完成上级部门关联后重新预览。',
  },
  position_mapping_required: {
    label: '职位待关联',
    field: '职位',
    detail: '飞书职位尚未与主库职位建立映射，请先在「配置 → 目录映射 → 职位映射」完成关联后重新预览。',
  },
  position_mapping_ambiguous: {
    label: '职位映射存在多个重复目标',
    field: '职位',
    detail: '同一飞书职位文本关联了多个主库职位，请先在「配置 → 目录映射 → 职位映射」清理重复映射后重新预览。',
  },
  primary_department_ambiguous: {
    label: '飞书主部门归属不唯一',
    field: '所属部门',
    detail: '该人员在飞书通讯录中未设置唯一主部门（0 个或多个部门），请先在飞书明确主部门后重新预览。',
  },
  target_invalid: {
    label: '主库关联目标无效或不属于当前公司',
    field: '主库关联档案',
    detail: '关联的主库对象已停用、已离职、不属于当前同步公司，或主库主任职记录与主档不一致，请先核查主库记录。',
  },
  external_inactive: {
    label: '飞书账号或人员已停用',
    field: '账号状态',
    detail: '该人员在飞书通讯录中处于非启用状态，当前无法自动导入。',
  },
  identity_incomplete: {
    label: '飞书身份信息不完整',
    field: '飞书身份标识',
    detail: '飞书返回的身份标识字段缺失，请检查飞书通讯录权限与应用字段范围后重试。',
  },
  upstream_invalid: {
    label: '飞书返回数据格式异常',
    field: '飞书来源快照',
    detail: '飞书接口返回的数据结构不符合预期，请稍后重新生成预览或联系管理员排查。',
  },
  snapshot_incomplete: {
    label: '飞书通讯录快照不完整',
    field: '飞书来源快照',
    detail: '本次读取未能获取完整的飞书通讯录数据，请重新生成预览。',
  },
  feishu_unavailable: {
    label: '飞书服务暂不可用',
    field: '同步连接',
    detail: '飞书接口暂时不可用，请稍后重试。',
  },
  feishu_rejected: {
    label: '飞书权限或请求被拒绝',
    field: '同步授权',
    detail: '飞书应用权限不足或请求被拒，请检查应用通讯录授权配置。',
  },
  authorization_changed: {
    label: '授权范围已变更',
    field: '操作权限',
    detail: '执行期间操作人权限范围发生变化，请确认权限后重新生成预览。',
  },
  preview_timeout: {
    label: '预览读取超时',
    field: '同步任务',
    detail: '读取飞书通讯录超时，请重新生成预览。',
  },
  preview_expired: {
    label: '预览结果已过期',
    field: '同步任务',
    detail: '当前预览快照已过期，请重新生成预览后再核对。',
  },
  preview_failed: {
    label: '预览生成失败',
    field: '同步任务',
    detail: '预览生成未完成，请稍后重新生成预览。',
  },
  import_failed: {
    label: '资料导入失败',
    field: '导入执行',
    detail: '写入主库资料时失败，请检查主库记录状态后重新生成预览。',
  },
  confirmation_expired: {
    label: '确认依据已变化',
    field: '预览版本',
    detail: '主库数据或映射配置已在预览后变更，请重新生成预览。',
  },
  queue_unavailable: {
    label: '异步任务队列暂不可用',
    field: '同步服务',
    detail: '后台异步同步队列暂不可用，请稍后重试。',
  },
  approval_retry_exhausted: {
    label: '重试次数已耗尽，请手动核验',
    field: '执行状态',
    detail: '自动重试已达到上限，请人工核验对应飞书记录与主库状态。',
  },
};

export function describeSyncProblem(errorCode?: string | null, entityKind?: string | null): SyncProblemInfo {
  const code = errorCode?.trim() ?? '';
  if (code && SYNC_PROBLEM_MAP[code]) {
    return SYNC_PROBLEM_MAP[code];
  }
  const fallbackField =
    entityKind === 'DEPARTMENT'
      ? '部门名称 / 上级部门'
      : entityKind === 'POSITION'
        ? '职位名称'
        : '人员主库字段';
  return {
    label: '存在字段校验异常，待核对',
    field: fallbackField,
    detail: '当前记录未通过同步校验，请核对相关字段映射及主库状态后重新生成预览。',
  };
}
