const messages: Record<string, string> = {
  sso_unavailable: "飞书登录暂未配置完成，请联系管理员。",
  state_invalid: "登录请求已过期或失效，请重新使用飞书登录。",
  access_denied: "你已取消飞书授权，可以重新登录。",
  code_missing: "未收到完整的登录信息，请重新登录。",
  employee_not_provisioned: "员工编号尚未开通系统访问，请联系人员主库维护人。",
  account_inactive: "当前员工或飞书账号不可用，请联系管理员。",
  identity_conflict: "飞书身份与员工编号不一致，请联系管理员核对。",
  identity_incomplete:
    "无法读取完整员工信息，请联系管理员检查飞书权限与员工编号。",
  tenant_denied: "当前飞书组织尚未开通本系统。",
  feishu_unavailable: "飞书服务暂时不可用，请稍后重试。",
  feishu_rejected: "飞书授权失败，请联系管理员检查应用权限。",
  upstream_invalid: "飞书返回的信息不完整，请稍后重试。",
};

export function loginErrorMessage(code: string | null) {
  return code ? (messages[code] ?? "登录未完成，请重新登录或联系管理员。") : "";
}
