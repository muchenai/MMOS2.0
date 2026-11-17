import { expect, it } from "vitest";
import { financeValue, canEditField, canOpenOriginal, editablePayload, projectFinancialResponse, permittedCashQuery } from "./fieldAccess";

const full = { read: "full" as const, editable: true, exportable: true };
it("projects history review impact using both source amount decisions, not an invented grant", () => {
  expect(projectFinancialResponse("cash", { impact: "20.00", field_access: { income: full, expense: full } }).impact).toBe("20.00");
  expect(projectFinancialResponse("cash", { impact: "20.00", field_access: { income: full } }).impact).toBeNull();
});
it("maps handoff history status only to the event's own handoff decision", () => {
  for (const field_access of [{}, { status: full }, { handoff_status: full }]) {
    const result = projectFinancialResponse('invoice', { field_access: { handoff_status: full, status: full }, history: [{ status: 'READY', field_access }] });
    expect(result.history[0].status).toBe('handoff_status' in field_access ? 'READY' : null);
  }
});
it("omits retained cash filters immediately after their fields are revoked", () => {
  const query = { date_from: "2026-11-01", date_to: "2026-11-06", payer: "合成付款人", grain: "day" as const };
  expect(permittedCashQuery(query, {})).toEqual({ ...query, date_from: undefined, date_to: undefined, payer: undefined });
  expect(permittedCashQuery(query, { business_date: full, payer: full }, { period: full, payer: full })).toEqual(query);
  expect(permittedCashQuery(query, { business_date: full, payer: full }, {})).toEqual({ ...query, date_from: undefined, date_to: undefined, payer: undefined });
});
it("fails closed for missing metadata while preserving authorized zero and masked text", () => {
  expect(financeValue({}, "amount", "99.00")).toBeNull();
  expect(financeValue({ amount: full }, "amount", "0.00")).toBe("0.00");
  expect(financeValue({ taxpayer_id: { ...full, read: "masked" } }, "taxpayer_id", "***1234")).toBe("***1234");
  expect(canEditField({ amount: { ...full, read: "masked" } }, "amount")).toBe(false);
  expect(canOpenOriginal(undefined, "invoice_file")).toBe(false);
});
it("omits unauthorized defaults and projects nested repeated facts", () => {
  expect(editablePayload({ amount: full }, { amount: "10", remarks: "", expense: "0" })).toEqual({ amount: "10" });
  const row = projectFinancialResponse("invoice", { amount: "90", field_access: {}, allocations: [{ amount: "90", taxpayer_id: "SECRET" }] });
  expect(row.amount).toBeNull();
  expect(row.allocations[0].taxpayer_id).toBeNull();
  expect(projectFinancialResponse("position_cost", { field_access: {}, start: "2026-11", end: "2026-12" }).start).toBeNull();
});

it("scrubs company confirmation audit facts without hiding its technical state", () => {
  const row = { company_confirmed: true, company_confirmed_at: "2026-11-12T08:00:00Z", company_confirmed_by_id: 8, company_confirmed_by_name: "财务小陈", field_access: {} };
  expect(projectFinancialResponse("invoice", row)).toMatchObject({ company_confirmed: true, company_confirmed_at: null, company_confirmed_by_id: null, company_confirmed_by_name: null });
  expect(projectFinancialResponse("invoice", { ...row, field_access: { confirmed_at: full, confirmed_by_name: full } })).toMatchObject({ company_confirmed: true, company_confirmed_at: "2026-11-12T08:00:00Z", company_confirmed_by_id: 8, company_confirmed_by_name: "财务小陈" });
});

it("protects cash actor names using the canonical actor permission", () => {
  expect(projectFinancialResponse("cash", { recorded_actor_name: "操作人甲", field_access: { recorded_actor: full } }).recorded_actor_name).toBe("操作人甲");
  expect(projectFinancialResponse("cash", { recorded_actor_name: "保密姓名", field_access: {} }).recorded_actor_name).toBeNull();
});
