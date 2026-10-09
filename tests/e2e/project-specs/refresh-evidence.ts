import { expect, type Page, type Request, type Response } from "@playwright/test";

// Observe only this action's endpoints. Never log headers, cookies, bodies or query strings.
export async function mutationAndRefresh<Post, Get>(
  page: Page, label: string, postPath: string, getUrl: string, action: () => Promise<unknown>,
): Promise<{ post: Post; refreshed: Get }> {
  const started = Date.now();
  const watched = new Set<Request>();
  const matches = (request: Request, method: string, endpoint: string) => {
    const url = new URL(request.url());
    const expected = new URL(endpoint, page.url());
    return request.method() === method && url.pathname === expected.pathname && url.search === expected.search;
  };
  const log = (request: Request, event: string, status?: number) => console.log(JSON.stringify({
    label, event, method: request.method(), path: new URL(request.url()).pathname,
    elapsed_ms: Date.now() - started, ...(status === undefined ? {} : { status }),
  }));
  const onRequest = (request: Request) => {
    if (matches(request, "POST", postPath) || matches(request, "GET", getUrl)) {
      watched.add(request); log(request, "start");
    }
  };
  const onFinished = (request: Request) => { if (watched.has(request)) log(request, "finished"); };
  const onFailed = (request: Request) => { if (watched.has(request)) log(request, "failed"); };
  page.on("request", onRequest); page.on("requestfinished", onFinished); page.on("requestfailed", onFailed);
  const complete = async <Body>(response: Response | null): Promise<Body> => {
    expect(response, `${label}: response missing`).not.toBeNull();
    log(response!.request(), "headers", response!.status());
    expect(await response!.finished(), `${label}: response transfer failed`).toBeNull();
    const body: Body = await response!.json();
    expect(response!.status(), `${label}: completed response status`).toBe(200);
    return body;
  };
  // Register before clicking, then bind the GET response to this exact new request object.
  const post = page.waitForResponse(response => matches(response.request(), "POST", postPath))
    .then(response => complete<Post>(response));
  const refreshed = page.waitForRequest(request => matches(request, "GET", getUrl))
    .then(request => request.response()).then(response => complete<Get>(response));
  try {
    const [, postBody, getBody] = await Promise.all([action(), post, refreshed]);
    return { post: postBody, refreshed: getBody };
  } catch (error) {
    console.log(JSON.stringify({ label, event: "verification_failed", elapsed_ms: Date.now() - started }));
    throw error;
  } finally {
    page.off("request", onRequest); page.off("requestfinished", onFinished); page.off("requestfailed", onFailed);
  }
}
