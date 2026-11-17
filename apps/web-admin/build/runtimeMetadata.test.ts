// @vitest-environment node
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { execFileSync } from "node:child_process";
import { afterEach, expect, it } from "vitest";
import { runtimeMetadata } from "./runtimeMetadata";
const folders: string[] = [];
function folder() { const path = mkdtempSync(join(tmpdir(), "mmos-build-")); folders.push(path); return path; }
function git(cwd: string, ...args: string[]) { return execFileSync("git", args, { cwd, encoding: "utf8" }).trim(); }
function repository() { const cwd = folder(); git(cwd, "init", "--initial-branch=main"); git(cwd, "config", "user.email", "test@example.invalid"); git(cwd, "config", "user.name", "Test"); writeFileSync(join(cwd, "tracked"), "original"); git(cwd, "add", "."); git(cwd, "commit", "-m", "initial"); return cwd; }
afterEach(() => { folders.forEach(path => rmSync(path, { recursive: true, force: true })); folders.length = 0; });
it("captures the clean full Git revision and controlled build timestamp", () => {
  const cwd = repository(); expect(runtimeMetadata({ cwd, now: new Date("2026-11-06T00:00:00Z") })).toEqual({ revision: git(cwd, "rev-parse", "HEAD"), builtAt: "2026-11-06T00:00:00.000Z" });
});
it.each(["tracked", "untracked"])("marks %s changes dirty even with an explicit clean release", file => {
  const cwd = repository(); const revision = git(cwd, "rev-parse", "HEAD"); writeFileSync(join(cwd, file), "changed");
  expect(runtimeMetadata({ cwd, releaseRevision: revision }).revision).toBe(revision + "-dirty");
});
it("uses a validated explicit release in source-free builds", () => {
  expect(runtimeMetadata({ cwd: folder(), releaseRevision: "release-2026.11.06" }).revision).toBe("release-2026.11.06");
});
it("keeps missing Git metadata unknown", () => { expect(runtimeMetadata({ cwd: folder() }).revision).toBeNull(); });
it.each(["../private", "https://host/token", "bad value", "x".repeat(129)])("rejects invalid release identifiers %s", releaseRevision => {
  expect(() => runtimeMetadata({ cwd: folder(), releaseRevision })).toThrow(/release/i);
});
