import { beforeEach, expect, it } from "vitest";
import { defaultProjectColumnKeys, readProjectColumns, saveProjectColumns } from "./projectColumnPreferences";

beforeEach(() => localStorage.clear());

it("keeps only identifier columns required while saving selected fields for one user", () => {
  localStorage.setItem("erp.project-columns.v3.7", JSON.stringify(["customer_name", "pm_name"]));
  expect(readProjectColumns(7)).toEqual(["project_code", "project_name", "pm_name"]);
  expect(saveProjectColumns(7, ["pm_name", "project_code", "unknown", "customer_name"])).toEqual([
    "project_code", "project_name", "pm_name",
  ]);
  expect(readProjectColumns(7)).toEqual(["project_code", "project_name", "pm_name"]);
  expect(readProjectColumns(8)).toEqual(defaultProjectColumnKeys);
  expect(readProjectColumns(8)).toContain("phase");
});

it("uses the default columns when a stored preference is malformed", () => {
  localStorage.setItem("erp.project-columns.v1.7", "{bad json");
  expect(readProjectColumns(7)).toEqual(defaultProjectColumnKeys);
});

it("adds signing to an old saved layout once but respects a new explicit hide", () => {
  localStorage.setItem("erp.project-columns.v1.7", JSON.stringify(["project_code", "project_name", "status"]));
  expect(readProjectColumns(7)).toEqual(["project_code", "project_name", "status", "signing_summary", "project_group"]);
  saveProjectColumns(7, ["project_code", "project_name", "status"]);
  expect(readProjectColumns(7)).toEqual(["project_code", "project_name", "status"]);
});

it("adds project groups to a v2 layout once and remembers an explicit hide", () => {
  localStorage.setItem("erp.project-columns.v2.7", JSON.stringify(["project_code", "project_name", "status"]));
  expect(readProjectColumns(7)).toEqual(["project_code", "project_name", "status", "project_group"]);
  saveProjectColumns(7, ["project_code", "project_name", "status"]);
  expect(readProjectColumns(7)).toEqual(["project_code", "project_name", "status"]);
});
