import { expect, it } from "vitest";
import { cashAllocationInputs } from "./cashAllocationInputs";

it("submits only the chosen association and amount without derived source defaults", () => {
  expect(cashAllocationInputs([{ target: { value: "RECEIVABLE:21", label: "合成候选" }, amount: "10.00" }])).toEqual([{ receivable_id: 21, amount: "10.00" }]);
});
