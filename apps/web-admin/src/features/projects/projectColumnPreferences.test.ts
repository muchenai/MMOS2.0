import { beforeEach, expect, it } from "vitest";
import { defaultProjectColumnKeys, readProjectColumns, saveProjectColumns } from "./projectColumnPreferences";

beforeEach(() => localStorage.clear());

it("keeps only identifier columns required while saving selected fields for one user", () => {
  localStorage.setItem("erp.project-columns.v4.7", JSON.stringify(["customer_name", "pm_name"]));
  expect(readProjectColumns(7)).toEqual(["project_code", "project_name", "pm_name"]);
  expect(saveProjectColumns(7, ["pm_name", "project_code", "unknown", "customer_name"])).toEqual([
    "project_code", "project_name", "pm_name",
  ]);
  expect(readProjectColumns(7)).toEqual(["project_code", "project_name", "pm_name"]);
  expect(readProjectColumns(8)).toEqual(defaultProjectColumnKeys);
  expect(readProjectColumns(8)).toContain("phase");
  expect(readProjectColumns(8)).toContain("is_subproject");
});

it("uses the default columns when a stored preference is malformed", () => {
  localStorage.setItem("erp.project-columns.v1.7", "{bad json");
  expect(readProjectColumns(7)).toEqual(defaultProjectColumnKeys);
});

it("adds signing, project groups and subproject column to a v1 layout once but respects a new explicit hide", () => {
  localStorage.setItem("erp.project-columns.v1.7", JSON.stringify(["project_code", "project_name", "status"]));
  expect(readProjectColumns(7)).toEqual(["project_code", "project_name", "is_subproject", "status", "signing_summary", "project_group"]);
  saveProjectColumns(7, ["project_code", "project_name", "status"]);
  expect(readProjectColumns(7)).toEqual(["project_code", "project_name", "status"]);
});

it("adds project groups and subproject column to a v2 layout once and remembers an explicit hide", () => {
  localStorage.setItem("erp.project-columns.v2.7", JSON.stringify(["project_code", "project_name", "status"]));
  expect(readProjectColumns(7)).toEqual(["project_code", "project_name", "is_subproject", "status", "project_group"]);
  saveProjectColumns(7, ["project_code", "project_name", "status"]);
  expect(readProjectColumns(7)).toEqual(["project_code", "project_name", "status"]);
});

it("adds subproject column to a v3 layout once without restoring hidden v2/v3 columns", () => {
  localStorage.setItem("erp.project-columns.v3.7", JSON.stringify(["project_code", "project_name", "status"]));
  expect(readProjectColumns(7)).toEqual(["project_code", "project_name", "is_subproject", "status"]);
  saveProjectColumns(7, ["project_code", "project_name", "status"]);
  expect(readProjectColumns(7)).toEqual(["project_code", "project_name", "status"]);
});
