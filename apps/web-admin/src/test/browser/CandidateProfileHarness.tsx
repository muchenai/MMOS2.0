/** Synthetic read-only transport for in-app browser acceptance. */
import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { AppProviders } from "../../app/AppProviders";
import { EMPTY_CAPABILITIES } from "../../features/projects/permissions";
import fixture from "../candidateProfileFixture.json";

const capabilities = { ...EMPTY_CAPABILITIES, operations: {
  "hr.view_onboarding_candidates": true,
  "hr.view_formal_candidate_register": true,
} };
const originalFetch = window.fetch.bind(window);
let detailReads = 0;
window.fetch = async (input, init) => {
  const request = new Request(input, init);
  const url = new URL(request.url);
  if (!url.pathname.startsWith("/api/")) return originalFetch(input, init);
  if (request.method !== "GET") return new Response("Read-only fixture", { status: 405 });
  if (url.pathname === "/api/v1/hr/candidates") {
    return Response.json({ items: [fixture], total: 1, page: 1, page_size: 20 });
  }
  if (url.pathname === "/api/v1/hr/candidates/42") {
    detailReads += 1;
    return Response.json({ ...fixture, source_read: detailReads > 1
      ? { state: "failed", read_at: fixture.source_read.read_at, error_code: "candidate_source_unavailable" }
      : fixture.source_read });
  }
  return new Response("Not found", { status: 404 });
};

const { default: BusinessPages } = await import("../../features/projects/BusinessPages");

export function Harness() {
  const [path, setPath] = useState("/hr/candidates");
  useEffect(() => {
    const back = () => setPath(window.location.pathname);
    window.addEventListener("popstate", back);
    return () => window.removeEventListener("popstate", back);
  }, []);
  const navigate = (target: string) => {
    window.history.pushState(null, "", target);
    setPath(target.split("?")[0]);
  };
  return <AppProviders><main style={{ padding: 20, minWidth: 0, maxWidth: 1440, margin: "auto" }}>
    <BusinessPages path={path} capabilities={capabilities} userId={1} navigate={navigate} />
  </main></AppProviders>;
}

const root = createRoot(document.getElementById("root")!);
root.render(<Harness />);
if (import.meta.hot) {
  import.meta.hot.dispose(() => {
    root.unmount();
    window.fetch = originalFetch;
  });
}
