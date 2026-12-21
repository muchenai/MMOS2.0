import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { PersonContractsPanel } from "./PersonContractsPanel";
import { hrApi } from "./api";

vi.mock("./api", () => ({
  hrApi: {
    historicalContracts: vi.fn(),
    localOnboardingContracts: vi.fn(),
  },
  onboardingContractPdfPath: (id: number) => `/api/v1/hr/onboarding-contract-samples/${id}/pdf`,
}));

it("requests only the selected person's permitted contract history", async () => {
  vi.mocked(hrApi.historicalContracts).mockResolvedValue({
    can_add: false,
    count: 1,
    items: [{
      id: 101, person_name: "合同所属人员", employee_no: "MCE001",
      contract_type: "劳动合同", contract_number: "HR-101", contract_form: "", affiliation: "",
      company_name: "", contract_category: "", pending_review: false, pending_review_reason: "",
      signed_at: null, has_original: true, can_view_original: false, can_download_original: false,
      can_edit: false, can_replace_original: false, revision: 0,
      deleted: false, can_restore: false, provider_managed: false,
      execution: { state: "in_effect", term_type: "fixed", starts_on: "2026-11-01", ends_on: "2027-11-01", revision: 0, issue: null },
    }],
  });
  render(<PersonContractsPanel personId={8} readOnboarding={false} readHistorical />);
  expect(await screen.findByText("HR-101")).toBeInTheDocument();
  expect(screen.getByText("已归档")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "查看原件" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "查看详情" }));
  const dialog = within(await screen.findByRole("dialog"));
  expect(dialog.getByText("记录版本")).toBeInTheDocument();
  expect(dialog.getByText("原件状态")).toBeInTheDocument();
  expect(dialog.getByText("执行状态")).toBeInTheDocument();
  expect(hrApi.historicalContracts).toHaveBeenCalledWith("", 0, expect.any(AbortSignal), 8);
  expect(hrApi.localOnboardingContracts).not.toHaveBeenCalled();
});
