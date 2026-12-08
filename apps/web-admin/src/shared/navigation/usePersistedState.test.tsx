import { afterEach, describe, expect, it } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { PilotNavigationProvider } from "./PilotNavigationProvider";
import {
  useClampPage,
  usePersistedEntityState,
  usePersistedState,
  useUrlSyncedPersistedState,
} from "./usePersistedState";

afterEach(() => {
  sessionStorage.clear();
  window.history.replaceState(null, "", "/");
});

function PersistedDemo() {
  const [state, setState, reset] = usePersistedState("demo.list", { q: "", page: 1 });
  return (
    <>
      <output>{JSON.stringify(state)}</output>
      <button onClick={() => setState({ q: "alpha", page: 3 })}>Apply</button>
      <button onClick={reset}>Reset</button>
    </>
  );
}

function UrlSyncedDemo() {
  const [state, setState, reset] = useUrlSyncedPersistedState({
    slotKey: "demo.url",
    defaultValue: { tab: "a", q: "", page: 1 },
    ownedParams: ["tab", "q", "page"],
    readFromUrl: (params, fb) => ({
      tab: params.get("tab") ?? fb.tab,
      q: params.get("q") ?? fb.q,
      page: Number(params.get("page")) || fb.page,
    }),
    writeToUrl: (value, params) => {
      if (value.tab !== "a") params.set("tab", value.tab);
      if (value.q) params.set("q", value.q);
      if (value.page > 1) params.set("page", String(value.page));
    },
  });
  return (
    <>
      <output>{JSON.stringify(state)}</output>
      <button onClick={() => setState({ tab: "b", q: "hello", page: 2 })}>Change</button>
      <button onClick={reset}>Reset</button>
    </>
  );
}

function EntityTabDemo({ id }: { id: number }) {
  const [tab, setTab] = usePersistedEntityState("detail.demo", id, "basic");
  return (
    <>
      <output>{tab}</output>
      <button onClick={() => setTab("finance")}>Switch</button>
    </>
  );
}

function ClampDemo({ total }: { total: number }) {
  const [state, setState] = usePersistedState("demo.clamp", { page: 4 });
  useClampPage(total, state.page, 20, (page) => setState({ page }));
  return <output>{state.page}</output>;
}

describe("usePersistedState & useUrlSyncedPersistedState", () => {
  it("persists across unmount, remount and reload when inside user-scoped PilotNavigationProvider", () => {
    const view = render(
      <PilotNavigationProvider userId={7} path="/demo">
        <PersistedDemo />
      </PilotNavigationProvider>,
    );
    fireEvent.click(screen.getByText("Apply"));
    expect(screen.getByRole("status")).toHaveTextContent('{"q":"alpha","page":3}');
    view.unmount();

    // Fresh provider simulates full page reload (F5) for same user.
    render(
      <PilotNavigationProvider userId={7} path="/demo">
        <PersistedDemo />
      </PilotNavigationProvider>,
    );
    expect(screen.getByRole("status")).toHaveTextContent('{"q":"alpha","page":3}');
    fireEvent.click(screen.getByText("Reset"));
    expect(screen.getByRole("status")).toHaveTextContent('{"q":"","page":1}');
  });

  it("degrades to ordinary local state when rendered outside PilotNavigationProvider", () => {
    const first = render(<PersistedDemo />);
    fireEvent.click(screen.getByText("Apply"));
    expect(screen.getByRole("status")).toHaveTextContent('{"q":"alpha","page":3}');
    first.unmount();

    render(<PersistedDemo />);
    expect(screen.getByRole("status")).toHaveTextContent('{"q":"","page":1}');
    expect(sessionStorage.length).toBe(0);
  });

  it("enforces Explicit URL > Session Cache > Default and restores bare breadcrumb visits", () => {
    window.history.replaceState(null, "", "/demo");
    const first = render(
      <PilotNavigationProvider userId={9} path="/demo">
        <UrlSyncedDemo />
      </PilotNavigationProvider>,
    );
    fireEvent.click(screen.getByText("Change"));
    expect(window.location.search).toBe("?tab=b&q=hello&page=2");
    first.unmount();

    // Navigating back via bare breadcrumb strips query -> restores from session cache and mirrors URL.
    window.history.replaceState(null, "", "/demo");
    const second = render(
      <PilotNavigationProvider userId={9} path="/demo">
        <UrlSyncedDemo />
      </PilotNavigationProvider>,
    );
    expect(screen.getByRole("status")).toHaveTextContent('{"tab":"b","q":"hello","page":2}');
    expect(window.location.search).toBe("?tab=b&q=hello&page=2");

    // Deep-link popstate overrides current state and updates cache.
    act(() => {
      window.history.replaceState(null, "", "/demo?tab=c&q=deep");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    expect(screen.getByRole("status")).toHaveTextContent('{"tab":"c","q":"deep","page":1}');
    second.unmount();

    // Subsequent bare visit restores the deep-linked state.
    window.history.replaceState(null, "", "/demo");
    render(
      <PilotNavigationProvider userId={9} path="/demo">
        <UrlSyncedDemo />
      </PilotNavigationProvider>,
    );
    expect(screen.getByRole("status")).toHaveTextContent('{"tab":"c","q":"deep","page":1}');
  });

  it("persists entity detail tabs per ID across unmount and remount", () => {
    const view = render(
      <PilotNavigationProvider userId={3} path="/items/10">
        <EntityTabDemo id={10} />
      </PilotNavigationProvider>,
    );
    fireEvent.click(screen.getByText("Switch"));
    expect(screen.getByRole("status")).toHaveTextContent("finance");
    view.unmount();

    render(
      <PilotNavigationProvider userId={3} path="/items/10">
        <EntityTabDemo id={10} />
      </PilotNavigationProvider>,
    );
    expect(screen.getByRole("status")).toHaveTextContent("finance");
  });

  it("clamps out-of-range page down to the last valid page", () => {
    render(
      <PilotNavigationProvider userId={5} path="/demo">
        <ClampDemo total={35} />
      </PilotNavigationProvider>,
    );
    expect(screen.getByRole("status")).toHaveTextContent("2");
  });
});
