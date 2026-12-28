import { render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { BusinessAudit } from "./BusinessAudit";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));

beforeEach(() => {
  vi.clearAllMocks();
});

it("translates raw personnel_schedule object labels and actions into Chinese (R25-07)", async () => {
  get.mockResolvedValue({
    data: {
      total: 1,
      can_export: false,
      items: [
        {
          id: 101,
          event_id: "evt-101",
          actor_name: "项目经理甲",
          owner_name: "项目经理乙",
          acting_mode: "SELF",
          channel: "WEB",
          domain: "PROJECT",
          project_id: 7,
          object_type: "personnel_schedule",
          object_id: 34,
          label: "personnel_schedule #34",
          action: "personnel_schedule.loan_requested",
          action_code: "personnel_schedule.loan_requested",
          application_id: null,
          round: null,
          request_id: "req-101",
          command_id: "",
          execution_id: "",
          grant_id: "",
          job_name: "",
          job_id: "",
          confirmed_at: null,
          basis: {},
          changes: [],
          deliveries: [],
          created_at: "2026-12-02T10:36:13Z",
        },
      ],
    },
    response: new Response(),
  });

  render(
    <AppProviders>
      <BusinessAudit source="OBJECT" objectType="personnel_schedule" objectId={34} />
    </AppProviders>,
  );

  expect(await screen.findByText("人员调配记录")).toBeVisible();
  expect(screen.getByText("申请短期使用")).toBeVisible();
  expect(screen.queryByText(/personnel_schedule/)).toBeNull();
});
