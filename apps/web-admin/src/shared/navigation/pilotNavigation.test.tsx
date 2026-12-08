import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { expect, it } from "vitest";
import { PilotNavigationProvider } from "./PilotNavigationProvider";
import {
  usePilotFilters,
  useProjectBackTarget,
  useProjectListReturn,
  useQuotationReturn,
  useReturnOrigin,
} from "./pilotNavigation";
import { initialPilotFilters } from "./pilotNavigation";
import { BEFORE_NAVIGATE, canLeavePage } from "../navigationGuard";

function List() {
  const [filters, setFilters] = usePilotFilters("quotations");
  return <><output>{JSON.stringify(filters)}</output><button onClick={() => setFilters({ stage: "SUCCEEDED", search: "private customer", page: 3 })}>Filter</button></>;
}
function Detail() { return <output>{useProjectListReturn(12)}</output>; }
it("provides bounded acceptance and HR filter slots", () => {
  expect(initialPilotFilters).toMatchObject({
    projectSearch: "",
    applications: { stage: "available", search: "" },
    acceptances: { search: "", stage: "ALL", page: 1 },
    hrProbation: { q: "", offset: 0, limit: 20 },
    hrTransfer: { q: "", offset: 0, limit: 20 },
    hrResignation: { q: "", offset: 0, limit: 20 },
  });
  expect(Object.keys(initialPilotFilters)).toHaveLength(8);
});
it("preserves acceptance origin through same-project sections and clears unrelated navigation", () => {
  const view = render(<PilotNavigationProvider path="/acceptances"><Detail /></PilotNavigationProvider>);
  view.rerender(<PilotNavigationProvider path="/projects/12"><Detail /></PilotNavigationProvider>);
  expect(screen.getByRole("status")).toHaveTextContent("/acceptances");
  view.rerender(<PilotNavigationProvider path="/projects/12/outputs"><Detail /></PilotNavigationProvider>);
  expect(screen.getByRole("status")).toHaveTextContent("/acceptances");
  view.rerender(<PilotNavigationProvider path="/projects/13"><Detail /></PilotNavigationProvider>);
  expect(screen.getByRole("status")).toHaveTextContent("/projects");
});
function Harness({ account = "a" }: { account?: string }) {
  const [path, setPath] = useState("/quotations");
  return <PilotNavigationProvider key={account} path={path}>
    {path === "/quotations" ? <List /> : <Detail />}
    <button onClick={() => { if (canLeavePage()) setPath("/projects/12"); }}>Open</button>
    <button onClick={() => setPath("/quotations")}>Return</button>
  </PilotNavigationProvider>;
}
it("restores filters after the list actually unmounts and scopes them to the account", () => {
  const view = render(<Harness />);
  fireEvent.click(screen.getByText("Filter"));
  fireEvent.click(screen.getByText("Open"));
  expect(screen.getByRole("status")).toHaveTextContent("/quotations");
  fireEvent.click(screen.getByText("Return"));
  expect(screen.getByRole("status")).toHaveTextContent('"search":"private customer","page":3');
  view.rerender(<Harness account="b" />);
  expect(screen.getByRole("status")).toHaveTextContent('"search":"","page":1');
});
it("does not change return context when navigation is rejected", () => {
  render(<Harness />);
  const reject = (event: Event) => event.preventDefault();
  window.addEventListener(BEFORE_NAVIGATE, reject);
  try { fireEvent.click(screen.getByText("Open")); } finally { window.removeEventListener(BEFORE_NAVIGATE, reject); }
  expect(screen.getByText("Filter")).toBeVisible();
  expect(screen.getByRole("status")).toHaveTextContent('"stage":"ALL"');
});
it.each(["/projects/12", "https://evil.test/quotations", "//evil.test/quotations", "/quotations?return_to=https://evil.test"])("uses the default destination for direct or invalid origins: %s", path => {
  const view = render(<PilotNavigationProvider path={path}><Detail /></PilotNavigationProvider>);
  view.rerender(<PilotNavigationProvider path="/projects/12"><Detail /></PilotNavigationProvider>);
  expect(screen.getByRole("status")).toHaveTextContent("/projects");
});
function OutputFilters() {
  const [filters, setFilters] = usePilotFilters("outputs");
  return <><output>{JSON.stringify(filters)}</output><button onClick={() => setFilters({ search: "project", source: "CONFIGURED", syncStatus: "FAILED", projectId: 12, page: 2, dates: ["2026-11-01", "2026-11-05"] })}>Output filter</button></>;
}
it("restores all output UI filters across detail unmount and remount", () => {
  const view = render(<PilotNavigationProvider path="/outputs"><OutputFilters /></PilotNavigationProvider>);
  fireEvent.click(screen.getByText("Output filter"));
  const saved = screen.getByRole("status").textContent;
  view.rerender(<PilotNavigationProvider path="/outputs/projects/12"><div>Detail</div></PilotNavigationProvider>);
  view.rerender(<PilotNavigationProvider path="/outputs"><OutputFilters /></PilotNavigationProvider>);
  expect(screen.getByRole("status").textContent).toBe(saved);
});

it.each(["/quotations/12", "/quotations/12/edit", "/quotations/12/amend"])("returns to quotations after same-project form redirects: %s", path => {
  const view = render(<PilotNavigationProvider path={path}><Detail /></PilotNavigationProvider>);
  view.rerender(<PilotNavigationProvider path="/projects/12"><Detail /></PilotNavigationProvider>);
  expect(screen.getByRole("status")).toHaveTextContent("/quotations");
});
it("does not reuse another project's quotation origin", () => {
  const view = render(<PilotNavigationProvider path="/quotations/13/edit"><Detail /></PilotNavigationProvider>);
  view.rerender(<PilotNavigationProvider path="/projects/12"><Detail /></PilotNavigationProvider>);
  expect(screen.getByRole("status")).toHaveTextContent("/projects");
});

function QuotationReturn() { return <output>{useQuotationReturn(12)}</output>; }
it.each(["/projects", "/acceptances", "/quotations"])("preserves %s as the project's list origin across a quotation round trip", origin => {
  const view = render(<PilotNavigationProvider path={origin}><Detail /></PilotNavigationProvider>);
  for (const path of ["/projects/12", "/projects/12/stages", "/quotations/12/edit", "/quotations/12", "/projects/12/stages", "/projects/12"]) {
    view.rerender(<PilotNavigationProvider path={path}><Detail /></PilotNavigationProvider>);
  }
  expect(screen.getByRole("status")).toHaveTextContent(origin);
});
it("retains the project source through legacy quotation redirects and clears unrelated navigation", () => {
  const view = render(<PilotNavigationProvider path="/projects/12/stages"><QuotationReturn /></PilotNavigationProvider>);
  view.rerender(<PilotNavigationProvider path="/quotations/12/edit"><QuotationReturn /></PilotNavigationProvider>);
  expect(screen.getByRole("status")).toHaveTextContent("/projects/12/stages");
  view.rerender(<PilotNavigationProvider path="/quotations/12"><QuotationReturn /></PilotNavigationProvider>);
  expect(screen.getByRole("status")).toHaveTextContent("/projects/12/stages");
  view.rerender(<PilotNavigationProvider path="/quotations"><QuotationReturn /></PilotNavigationProvider>);
  view.rerender(<PilotNavigationProvider path="/quotations/12"><QuotationReturn /></PilotNavigationProvider>);
  expect(screen.getByRole("status")).toHaveTextContent("/quotations");
});

it.each(["/trials", "/trials/12"])("returns a quotation to its trial source %s", path => {
  const view = render(<PilotNavigationProvider path={path}><QuotationReturn /></PilotNavigationProvider>);
  view.rerender(<PilotNavigationProvider path="/quotations/12"><QuotationReturn /></PilotNavigationProvider>);
  expect(screen.getByRole("status")).toHaveTextContent(path);
});

function PersonOrigin({ id }: { id: number }) {
  const origin = useReturnOrigin(`person:${id}`);
  return <output>{origin?.path ?? "/people"}</output>;
}

function ProjectBack({ id }: { id: number }) {
  const target = useProjectBackTarget(id);
  return <output>{`${target.label}:${target.path}`}</output>;
}

it("preserves return origins across nested detail round-trips without bounce-back loops", () => {
  sessionStorage.clear();
  const view = render(
    <PilotNavigationProvider userId={11} path="/project-people">
      <PersonOrigin id={42} />
    </PilotNavigationProvider>,
  );
  view.rerender(
    <PilotNavigationProvider userId={11} path="/people/42" previousLocation="/project-people?view=requests">
      <PersonOrigin id={42} />
    </PilotNavigationProvider>,
  );
  expect(screen.getByRole("status")).toHaveTextContent("/project-people?view=requests");

  // Drill into approval detail from person detail, then return back to person detail.
  view.rerender(
    <PilotNavigationProvider userId={11} path="/hr-approvals/CODE-1" previousLocation="/people/42">
      <PersonOrigin id={42} />
    </PilotNavigationProvider>,
  );
  view.rerender(
    <PilotNavigationProvider userId={11} path="/people/42" previousLocation="/hr-approvals/CODE-1">
      <PersonOrigin id={42} />
    </PilotNavigationProvider>,
  );
  expect(screen.getByRole("status")).toHaveTextContent("/project-people?view=requests");
  sessionStorage.clear();
});

it("keeps project list return origin through uppercase startup and nested finance paths", () => {
  const view = render(<PilotNavigationProvider path="/applications"><ProjectBack id={12} /></PilotNavigationProvider>);
  view.rerender(<PilotNavigationProvider path="/projects/12" previousLocation="/applications"><ProjectBack id={12} /></PilotNavigationProvider>);
  expect(screen.getByRole("status")).toHaveTextContent("返回立项申请:/applications");
  view.rerender(<PilotNavigationProvider path="/projects/12/startup/OUTPUT" previousLocation="/projects/12"><ProjectBack id={12} /></PilotNavigationProvider>);
  expect(screen.getByRole("status")).toHaveTextContent("返回立项申请:/applications");
  view.rerender(<PilotNavigationProvider path="/projects/12/finance/invoices/99" previousLocation="/projects/12/startup/OUTPUT"><ProjectBack id={12} /></PilotNavigationProvider>);
  expect(screen.getByRole("status")).toHaveTextContent("返回立项申请:/applications");
});
