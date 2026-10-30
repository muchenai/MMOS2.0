import { expect, it } from "vitest";
import { ApiError, errorText, result } from "./api";

it("keeps business conflicts specific instead of telling users to discard edits", () => {
  expect(new ApiError(409, "需求已被承接").message).toBe("需求已被承接");
  expect(new ApiError(409, "客户已有业务引用，请改为停用").message).not.toContain("刷新后重新编辑");
});

it.each([401, 403, 404, 409, 422, 500])("does not blame the network for an HTTP %s response without detail", status => {
  const error = new ApiError(status, undefined);
  expect(error.status).toBe(status);
  expect(error.message).not.toContain("网络");
  expect(error.message.length).toBeGreaterThan(0);
});

it("identifies known validation fields without exposing raw input or framework English", () => {
  const text = errorText([{ type: "missing", loc: ["body", "payload", "started_on"], msg: "Field required", input: "PRIVATE_VALUE" }]);
  expect(text).toContain("起始日期");
  expect(text).toContain("必填");
  expect(text).not.toMatch(/PRIVATE_VALUE|Field required|payload/);
});

it("deduplicates validation errors and handles unknown shapes without guessing a field", () => {
  expect(errorText([{ msg: "请输入合法日期" }, { msg: "请输入合法日期" }]).split("请输入合法日期")).toHaveLength(2);
  expect(errorText([{ type: "int_parsing", loc: ["body", "secret_field"], msg: "Input should be a valid integer", input: "PRIVATE_VALUE" }])).not.toMatch(/secret_field|PRIVATE_VALUE|Input should/);
  expect(errorText([])).toBeTruthy();
});

it("preserves safe server validation messages and rejects malformed response details", async () => {
  await expect(result(Promise.resolve({ error: { detail: "请上传签单凭证" }, response: new Response(null, { status: 422 }) }))).rejects.toThrow("请上传签单凭证");
  await expect(result(Promise.resolve({ error: { detail: { input: "PRIVATE_VALUE" } }, response: new Response(null, { status: 500 }) }))).rejects.not.toThrow("PRIVATE_VALUE");
});
