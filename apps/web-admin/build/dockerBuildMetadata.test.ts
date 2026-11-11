// @vitest-environment node
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, it } from "vitest";
const backendDockerfile = readFileSync(new URL("../../erp-server/Dockerfile", import.meta.url), "utf8");
const compose = readFileSync(new URL("../../../deploy/compose/compose.yaml", import.meta.url), "utf8");
it("wires the same optional compose release argument to both image builders", () => {
  expect(compose.match(/MMOS_RELEASE_REVISION: \$\{MMOS_RELEASE_REVISION:-\}/g)).toHaveLength(2);
  expect(backendDockerfile).toContain("ARG MMOS_RELEASE_REVISION");
});
it.each(["release-2026.11.06", "release-2026.11.06-dirty"])("stamps validated immutable backend release %s", revision => {
  const command = backendDockerfile.match(/^RUN python -c '(.+)'$/m)?.[1];
  expect(command).toBeDefined();
  const cwd = mkdtempSync(join(tmpdir(), "mmos-image-revision-"));
  try {
    execFileSync("python", ["-c", command!], { cwd, env: { ...process.env, MMOS_RELEASE_REVISION: revision } });
    expect(readFileSync(join(cwd, "REVISION"), "utf8").trim()).toBe(revision);
  } finally { rmSync(cwd, { recursive: true, force: true }); }
});
it.each(["", "../private", "bad value", "unknown", "none", "null", "x".repeat(129)])("rejects backend build release %s", revision => {
  const command = backendDockerfile.match(/^RUN python -c '(.+)'$/m)?.[1];
  expect(command).toBeDefined();
  const cwd = mkdtempSync(join(tmpdir(), "mmos-image-revision-"));
  try {
    expect(() => execFileSync("python", ["-c", command!], { cwd, env: { ...process.env, MMOS_RELEASE_REVISION: revision }, stdio: "pipe" })).toThrow();
  } finally { rmSync(cwd, { recursive: true, force: true }); }
});
