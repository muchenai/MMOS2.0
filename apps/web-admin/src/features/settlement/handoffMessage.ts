export function handoffFailureMessage(code: string, fallback = "交接失败，请重试"): string {
  return code === "CUSTOMER_INACTIVE" ? "客户已停用，请启用后重试财务交接" : fallback;
}
