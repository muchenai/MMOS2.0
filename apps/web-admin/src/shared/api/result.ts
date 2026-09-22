export class ApiError extends Error {
  status: number;

  constructor(status: number, detail: unknown) {
    super(
      status === 409
        ? `数据已更新，请刷新后重新编辑；请求也可能存在内容冲突。${errorText(detail)}`
        : errorText(detail),
    );
    this.status = status;
  }
}

export function errorText(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail))
    return detail
      .map((item: unknown) => {
        if (
          item &&
          typeof item === "object" &&
          "msg" in item &&
          typeof item.msg === "string"
        )
          return `字段校验未通过：${item.msg}`;
        return "字段校验未通过";
      })
      .join("；");
  return "请求未完成，请检查网络后重试。";
}

export async function result<T>(
  promise: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await promise;
  if (!response.ok || data === undefined)
    throw new ApiError(
      response.status,
      error && typeof error === "object" && "detail" in error
        ? error.detail
        : undefined,
    );
  return data;
}
