// @vitest-environment node
import { expect, test } from "vitest";
import config from "./vite.config";

test("local dev server uses the Feishu callback origin", () => {
  expect(config.server).toMatchObject({
    host: "localhost",
    port: 4175,
    strictPort: true,
  });
});
