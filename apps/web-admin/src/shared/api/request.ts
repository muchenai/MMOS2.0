/**
 * 文件上传 / 下载辅助：业务模块不要再手写 fetch。
 *
 * - 路径、路径参数与请求体仍由生成的 OpenAPI 类型检查（经 erpApi 调用）。
 * - 请求统一经 erpApi 中间件：CSRF、X-MMOS-User-Active、401 登录失效事件。
 * - 错误统一经 result()：ApiError（422 保留字段名）、403 触发权限刷新事件。
 * - AbortSignal 直接放进 erpApi 的 init（`{ ..., signal }`），中止后按 AbortError 拒绝且不触发事件。
 *
 * 用法：
 *   上传：result(erpApi.POST("/api/v1/...", { ...multipartBody({ file: file.name }, toFormData({ file })), signal }))
 *   下载：blobResult(erpApi.POST("/api/v1/.../preview-pdf", { params, body, parseAs: "blob", signal }))
 *         返回 { blob, headers, filename }，自定义头用 headers.get("X-MMOS-Pdf-Pages") 读取。
 */
import { result } from "../../features/projects/api";

type FieldValue = string | number | boolean | Blob | null | undefined;
type Settled<T> = { data?: T; error?: unknown; response: Response };

/** 构造 FormData：null/undefined 跳过，数组按同名字段依次追加，File 保留原文件名。 */
export function toFormData(fields: Record<string, FieldValue | readonly FieldValue[]>): FormData {
  const form = new FormData();
  for (const [name, value] of Object.entries(fields)) {
    const items: readonly FieldValue[] = Array.isArray(value) ? value : [value as FieldValue];
    for (const item of items) {
      if (item === null || item === undefined) continue;
      if (item instanceof File) form.append(name, item, item.name);
      else if (item instanceof Blob) form.append(name, item);
      else form.append(name, String(item));
    }
  }
  return form;
}

/**
 * multipart 请求的 init 片段：`body` 只用于满足生成类型（通常传文件名占位），
 * 实际发送 `form`。浏览器会自动带上 multipart 边界，不要手动设置 Content-Type。
 */
export function multipartBody<TBody>(body: TBody, form: FormData | (() => FormData)) {
  return {
    body,
    bodySerializer: () => (typeof form === "function" ? form() : form),
  };
}

/** 与 result() 相同的错误处理，额外返回响应头（如 X-MMOS-Preview-Token）。 */
export async function resultWithHeaders<T>(
  request: Promise<Settled<T>>,
  refreshOnDenied = true,
): Promise<{ data: T; headers: Headers }> {
  const settled = await request;
  const data = await result(Promise.resolve(settled), refreshOnDenied);
  return { data, headers: settled.response.headers };
}

export interface DownloadedFile {
  blob: Blob;
  headers: Headers;
  /** 来自 Content-Disposition，支持 RFC 5987 的 filename*（中文文件名）；没有时为 null。 */
  filename: string | null;
}

/** 下载文件：请求需带 `parseAs: "blob"`。 */
export async function blobResult(
  request: Promise<Settled<Blob>>,
  refreshOnDenied = true,
): Promise<DownloadedFile> {
  const { data, headers } = await resultWithHeaders(request, refreshOnDenied);
  return { blob: data, headers, filename: contentDispositionFilename(headers.get("Content-Disposition")) };
}

/** 解析 Content-Disposition 中的文件名，优先 filename*=UTF-8''…。 */
export function contentDispositionFilename(header: string | null): string | null {
  if (!header) return null;
  const encoded = /filename\*\s*=\s*([^']*)'[^']*'([^;]+)/i.exec(header);
  if (encoded) {
    try {
      return decodeURIComponent(encoded[2].trim().replace(/^"(.*)"$/, "$1"));
    } catch {
      // 编码不合法时退回普通 filename。
    }
  }
  const plain = /filename\s*=\s*(?:"([^"]*)"|([^;]+))/i.exec(header);
  const name = (plain?.[1] ?? plain?.[2])?.trim();
  return name || null;
}

/** 触发浏览器保存文件；稍后再释放 URL，避免下载开始前被撤销。 */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
