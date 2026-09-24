import { describe, expect, it } from "vitest";
import { activeNavigationKey, normalizePath } from "./router";

describe("application paths", () => {
  it.each([
    ["/login", "/"],
    ["/projects/12", "/projects"],
    ["/requirements/8", "/requirements"],
    ["/applications/3", "/applications"],
    ["/projects/12/trial", "/trials"],
    ["/trials", "/trials"],
    ["/todos", "/todos"],
    ["/available-requirements", "/available-requirements"],
  ])("maps %s to %s", (path, expected) => {
    expect(activeNavigationKey(normalizePath(path))).toBe(expected);
  });
});
