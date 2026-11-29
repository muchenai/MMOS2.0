/** A withheld total says so; a failed or pending one shows the neutral placeholder. */
export const withheld = (state: { data?: unknown; error?: Error }) => state.error ? "未能加载" : state.data ? "无权限" : undefined;
