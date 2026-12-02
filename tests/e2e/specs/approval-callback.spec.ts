import { expect, test } from "@playwright/test";

test("unverified approval callback fails closed without echoing the challenge", async ({
  request,
}) => {
  const response = await request.post(
    "/api/v1/integrations/feishu/approval/events",
    { data: { type: "url_verification", challenge: "untrusted-challenge" } },
  );

  expect(response.status()).toBe(503);
  const body: unknown = await response.json();
  expect(body).toEqual({
    code: "approval_callback_not_configured",
    message: expect.any(String),
  });
});
