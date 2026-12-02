import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { HistoricalPersonCheck } from "./HistoricalPersonCheck";
import { api } from "../projects/api";

vi.mock("../projects/api", async () => {
  const actual = await vi.importActual<typeof import("../projects/api")>("../projects/api");
  return {
    ...actual,
    api: {
      ...actual.api,
      checkHistoricalPerson: vi.fn(),
      historicalPersonOptions: vi.fn(),
      previewHistoricalPerson: vi.fn(),
      applyHistoricalPerson: vi.fn(),
    },
  };
});

describe("HistoricalPersonCheck", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.historicalPersonOptions).mockResolvedValue({
      companies: [{ id: 1, name: "重庆沐晨人工智能科技有限公司" }],
      departments: [{ id: 10, name: "数据部", company_id: 1 }],
      positions: [{ id: 100, name: "标注专员", company_id: 1, department_id: 10 }],
    });
  });

  it("blocks backfill when Feishu source verification fails", async () => {
    vi.mocked(api.checkHistoricalPerson).mockResolvedValue({
      already_recorded: false,
      source_ready: true,
      source_evidence: {
        status: "not_found",
        issue: "飞书人员主库中未找到该工号记录，暂不能按历史在职补录",
        source_reference: null,
        account_evidence_reference: null,
        name: null,
        hire_date: null,
        employment_type: null,
        employment_status: null,
        company_name: null,
        department_name: null,
        position_name: null,
      },
    });

    render(<HistoricalPersonCheck onClose={vi.fn()} onImported={vi.fn()} />);

    fireEvent.change(screen.getByLabelText("原员工编号"), { target: { value: "MCE00000909" } });
    fireEvent.click(screen.getByRole("button", { name: "核对主库" }));

    expect(await screen.findByText("飞书可信来源核验未通过，暂不能补录")).toBeInTheDocument();
    expect(screen.getByText("飞书人员主库中未找到该工号记录，暂不能按历史在职补录")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "预览补录" })).not.toBeInTheDocument();
  });

  it("auto-fills verified Feishu evidence, previews, and submits historical import", async () => {
    const onImported = vi.fn();
    vi.mocked(api.checkHistoricalPerson).mockResolvedValue({
      already_recorded: false,
      source_ready: true,
      source_evidence: {
        status: "verified",
        issue: null,
        source_reference: "feishu-personnel:recHist901",
        account_evidence_reference: "feishu-contact:ou_hist_901",
        name: "历史老员工",
        hire_date: "2023-05-08",
        employment_type: "FULL_TIME",
        employment_status: "在职",
        company_name: "重庆沐晨人工智能科技有限公司",
        department_name: "数据部",
        position_name: "标注专员",
      },
    });
    vi.mocked(api.previewHistoricalPerson).mockResolvedValue({
      company: "重庆沐晨人工智能科技有限公司",
      department: "数据部",
      position: "标注专员",
      preview_token: "tok-hist-901",
    });
    vi.mocked(api.applyHistoricalPerson).mockResolvedValue({
      person_id: 501,
      assignment_id: 801,
    });

    render(<HistoricalPersonCheck onClose={vi.fn()} onImported={onImported} />);

    fireEvent.change(screen.getByLabelText("原员工编号"), { target: { value: "MCE00000901" } });
    fireEvent.click(screen.getByRole("button", { name: "核对主库" }));

    expect(await screen.findByText("主库暂无此编号，且飞书人员主库与企业账号核验通过")).toBeInTheDocument();
    expect(screen.getByDisplayValue("历史老员工")).toBeInTheDocument();
    expect(screen.getByDisplayValue("feishu-personnel:recHist901")).toBeInTheDocument();
    expect(screen.getByDisplayValue("feishu-contact:ou_hist_901")).toBeInTheDocument();

    await waitFor(() => {
      expect(api.historicalPersonOptions).toHaveBeenCalled();
    });

    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "预览补录" }));

    expect(await screen.findByRole("button", { name: "确认补录" })).toBeInTheDocument();
    expect(api.previewHistoricalPerson).toHaveBeenCalledWith(
      expect.objectContaining({
        employee_no: "MCE00000901",
        name: "历史老员工",
        employment_type: "FULL_TIME",
        company_id: 1,
        department_id: 10,
        position_id: 100,
        hire_date: "2023-05-08",
        assignment_date: "2023-05-08",
        source_reference: "feishu-personnel:recHist901",
        account_evidence_reference: "feishu-contact:ou_hist_901",
        confirmed_prelaunch_employment: true,
      }),
    );

    fireEvent.click(screen.getByRole("button", { name: "确认补录" }));

    await waitFor(() => {
      expect(onImported).toHaveBeenCalledWith(501);
    });
  });
});
