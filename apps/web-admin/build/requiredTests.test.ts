// @vitest-environment node
import { expect, it } from "vitest";
import { requiredCases, verifyRequiredSuites } from "./requiredTests";

const successes = () => {
  const results = new Map<string, { name: string; state: string }[]>();
  for (const [path, name] of requiredCases) results.set(path, [{ name, state: "passed" }]);
  return results;
};
const [[target, required]] = requiredCases;

it("allows completed mandatory suites", () => {
  expect(() => verifyRequiredSuites(successes())).not.toThrow();
});

it.each([
  { tests: undefined },
  { tests: [] },
  { tests: [{ name: "other", state: "passed" }] },
  { tests: [{ name: required, state: "passed" }, { name: "other", state: "skipped" }] },
  { tests: [{ name: required, state: "failed" }] },
])("rejects a missing or incomplete mandatory suite ($tests)", ({ tests }) => {
  const results = successes();
  if (tests) results.set(target, tests);
  else results.delete(target);
  expect(() => verifyRequiredSuites(results)).toThrow(target);
});
