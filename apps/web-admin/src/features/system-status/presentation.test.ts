import { expect, it } from "vitest";
import type { Schema } from "../projects/api";
import { reasonLabel, versionVerdict } from "./presentation";
const status: Schema["SystemRuntimeStatus"] = {
  checked_at: "2026-11-06T00:00:00Z", backend_revision: "release-1", config_version: "v1",
  consistency: "match", consistency_reasons: [], jobs: [],
  components: ["project_worker", "project_beat", "web"].map(key => ({
    key, label: key, state: "ready", revision: "release-1", config_version: "v1", observed_at: "2026-11-06T00:00:00Z", reason_code: null,
  })),
};
it("compares clean browser, backend and worker versions", () => {
  expect(versionVerdict(status, "release-1")).toBe("match");
  expect(versionVerdict(status, "release-2")).toBe("mismatch");
});
it.each([null, "release-1-dirty"])("keeps browser identity %s unverified", revision => {
  expect(versionVerdict(status, revision)).toBe("unknown");
});
it("does not mask an authoritative mismatch with unknown browser metadata", () => {
  expect(versionVerdict({ ...status, consistency: "mismatch" }, null)).toBe("mismatch");
});
it("compares worker versions while preserving unknown or dirty worker identities", () => {
  const worker = status.components[0];
  expect(versionVerdict({ ...status, components: [{ ...worker, revision: "release-2" }] }, "release-1")).toBe("mismatch");
  expect(versionVerdict({ ...status, components: [{ ...worker, revision: null }] }, "release-1")).toBe("unknown");
  expect(versionVerdict({ ...status, components: [{ ...worker, revision: "release-1-dirty" }] }, "release-1")).toBe("unknown");
});
it("preserves backend uncertainty even when known versions match", () => {
  expect(versionVerdict({ ...status, consistency: "unknown" }, "release-1")).toBe("unknown");
});
it("requires configuration evidence for a green verdict", () => {
  expect(versionVerdict({ ...status, config_version: null }, "release-1")).toBe("unknown");
  const components = status.components.map(item => item.key === "project_beat" ? { ...item, config_version: null } : item);
  expect(versionVerdict({ ...status, components }, "release-1")).toBe("unknown");
  expect(versionVerdict({ ...status, config_version: "v2" }, "release-1")).toBe("mismatch");
});
it("does not report a match when a process is absent from the response", () => {
  expect(versionVerdict({ ...status, components: [] }, "release-1")).toBe("unknown");
  expect(versionVerdict({ ...status, components: status.components.filter(row => row.key !== "project_beat") }, "release-1")).toBe("unknown");
});
it("renders unfamiliar reason codes as safe generic text", () => {
  expect(reasonLabel("private-exception-text")).toBe("观测未核实");
  expect(reasonLabel(null)).toBe("—");
});

it.each([
  ["unavailable", "heartbeat_expired"],
  ["unknown", "heartbeat_future"],
  ["unavailable", "heartbeat_not_ready"],
  ["unknown", "heartbeat_malformed"],
  ["not_integrated", "signal_not_integrated"],
] as const)("excludes %s component identity with %s", (state, reason_code) => {
  const beat = { ...status.components[0], key: "project_beat", state, reason_code };
  const current = { ...status, backend_revision: "release-2", consistency: "unknown" as const,
    components: [{ ...status.components[0], revision: "release-2" }, beat] };
  expect(versionVerdict(current, "release-2")).toBe("unknown");
});
it.each([null, "release-1-dirty"])("preserves authoritative backend mismatch with browser %s", revision => {
  expect(versionVerdict({ ...status, consistency: "mismatch" }, revision)).toBe("mismatch");
});
it("preserves clean pair mismatches with an unavailable third member", () => {
  const current = { ...status, consistency: "unknown" as const,
    components: [...status.components, { ...status.components[0], key: "project_beat", state: "unavailable" as const }] };
  expect(versionVerdict(current, "release-2")).toBe("mismatch");
  expect(versionVerdict({ ...current, components: [{ ...status.components[0], revision: "release-2" }, current.components[1]] }, "release-1")).toBe("mismatch");
});
it("compares a ready web component identity", () => {
  expect(versionVerdict({ ...status, consistency: "unknown", components: [{ ...status.components[0], key: "web", revision: "release-2" }] }, "release-1")).toBe("mismatch");
});
