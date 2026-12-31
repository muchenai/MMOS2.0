import type { Reporter, TestModule } from "vitest/node";

// Local filtered runs use the default reporter. Keep these names aligned with the actual tests.
export const requiredCases = new Map([
  ["src/test/SummaryCards.test.tsx", "shows exact grouped amounts with a unit, meaning and hint"],
  ["src/shared/api/request.test.ts", "keeps 422 field names and refreshes permissions on 403"],
  ["src/features/projects/useResource.test.tsx",
    "does not revive an earlier result when switching back before the next query settles"],
]);

type Results = Map<string, { name: string; state: string }[]>;

export function verifyRequiredSuites(results: Results) {
  const incomplete: string[] = [];
  for (const [path, name] of requiredCases) {
    const tests = results.get(path) ?? [];
    if (!tests.some(test => test.name === name)) {
      incomplete.push(`${path} > ${name} (未收集)`);
    }
    for (const test of tests) {
      if (test.state !== "passed") incomplete.push(`${path} > ${test.name} (${test.state})`);
    }
  }
  if (incomplete.length) {
    throw new Error(`必跑回归未收集、跳过或失败：\n${incomplete.join("\n")}`);
  }
}

export default class RequiredTests implements Reporter {
  onTestRunEnd(modules: readonly TestModule[]) {
    const results: Results = new Map();
    for (const file of modules) {
      const path = file.relativeModuleId.replaceAll("\\", "/");
      if (requiredCases.has(path)) {
        results.set(path, Array.from(file.children.allTests(), test => ({
          name: test.name,
          state: test.result().state,
        })));
      }
    }
    verifyRequiredSuites(results);
  }
}
