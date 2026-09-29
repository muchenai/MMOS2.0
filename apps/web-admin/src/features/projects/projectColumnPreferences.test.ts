import { beforeEach, expect, it } from "vitest";
import { defaultProjectColumnKeys, readProjectColumns, saveProjectColumns } from "./projectColumnPreferences";

beforeEach(() => localStorage.clear());

it("keeps identifier and phase columns while saving only selected fields for one user", () => {
  expect(saveProjectColumns(7, ["customer_name", "project_code", "unknown", "customer_name"])).toEqual([
    "project_code", "project_name", "customer_name", "phase",
  ]);
  expect(readProjectColumns(7)).toEqual(["project_code", "project_name", "customer_name", "phase"]);
  expect(readProjectColumns(8)).toEqual(defaultProjectColumnKeys);
});

it("uses the default columns when a stored preference is malformed", () => {
  localStorage.setItem("erp.project-columns.v1.7", "{bad json");
  expect(readProjectColumns(7)).toEqual(defaultProjectColumnKeys);
});
