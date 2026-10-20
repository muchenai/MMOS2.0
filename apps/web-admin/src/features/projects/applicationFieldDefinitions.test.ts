import { expect, it } from "vitest";
import { applicationBusinessValues, applicationRoleChanges, rolePeople } from "./applicationFieldDefinitions";

it("normalizes old scalar IDs for display without writing them or clearing unbound historical text", () => {
  const snapshot = { pa_id: 11, pa: "历史PA", pa_employee_no: "E011", qa_lead_ids: [], qa_lead: "历史QA" };
  expect(applicationBusinessValues(snapshot)).toMatchObject({ pa_ids: [11], qa_lead_ids: [] });
  expect(rolePeople(snapshot, "pa")).toEqual([{ id: 11, name: "历史PA", employee_no: "E011" }]);
  expect(applicationRoleChanges(applicationBusinessValues(snapshot), snapshot, () => false)).toEqual({});
  expect(applicationRoleChanges({ pa_ids: [], qa_lead_ids: [] }, snapshot, name => name === "qa_lead_ids")).toEqual({ pa_ids: [], qa_lead_ids: [] });
});

it("writes only changed role arrays and preserves single-role null semantics", () => {
  expect(applicationRoleChanges({ pa_ids: [2, 3], qa_lead_ids: [3, 2], deputy_pm_id: undefined, mentor_pm_id: 8 }, { pa_ids: [2], qa_lead_ids: [2, 3], deputy_pm_id: 9, mentor_pm_id: 8 })).toEqual({ pa_ids: [2, 3], deputy_pm_id: null });
});

it("omits absent role fields rather than clearing assignments that were not part of the form", () => {
  expect(applicationRoleChanges({ mentor_pm_id: 8 }, { pa_ids: [2], qa_lead_ids: [3], deputy_pm_id: 9, mentor_pm_id: 8 })).toEqual({});
  expect(applicationRoleChanges({ pa_ids: [] }, { pa_ids: [2], qa_lead_ids: [3], deputy_pm_id: 9 })).toEqual({ pa_ids: [] });
});
