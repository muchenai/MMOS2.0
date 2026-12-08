import { afterEach, describe, expect, it } from "vitest";
import {
  clearAllPersistedPageStates,
  createAccountPageStore,
  PAGE_STATE_PREFIX,
} from "./pageStateStore";

afterEach(() => {
  sessionStorage.clear();
});

describe("pageStateStore", () => {
  it("persists account-scoped state in sessionStorage and isolates/prunes other accounts", () => {
    const storeA = createAccountPageStore("101");
    storeA.write("projects.list", { search: "alpha", page: 2 });
    expect(sessionStorage.getItem(`${PAGE_STATE_PREFIX}101:projects.list`)).toBe(
      JSON.stringify({ search: "alpha", page: 2 }),
    );

    // Simulating F5 reload for same account restores from sessionStorage.
    const storeAReloaded = createAccountPageStore("101");
    expect(storeAReloaded.read("projects.list", { search: "", page: 1 })).toEqual({
      search: "alpha",
      page: 2,
    });

    // Switching to another account prunes the previous account's keys.
    const storeB = createAccountPageStore("202");
    expect(sessionStorage.getItem(`${PAGE_STATE_PREFIX}101:projects.list`)).toBeNull();
    expect(storeB.read("projects.list", { search: "", page: 1 })).toEqual({
      search: "",
      page: 1,
    });
  });

  it("caps LRU entity entries at maxEntries and promotes updated keys", () => {
    const store = createAccountPageStore("1");
    store.writeLru("detail.project", "1", { tab: "a" }, 2);
    store.writeLru("detail.project", "2", { tab: "b" }, 2);
    store.writeLru("detail.project", "1", { tab: "a2" }, 2);
    store.writeLru("detail.project", "3", { tab: "c" }, 2);

    expect(store.readLru("detail.project", "2", { tab: "default" })).toEqual({ tab: "default" });
    expect(store.readLru("detail.project", "1", { tab: "default" })).toEqual({ tab: "a2" });
    expect(store.readLru("detail.project", "3", { tab: "default" })).toEqual({ tab: "c" });
  });

  it("falls back safely when stored JSON is malformed or rejected by normalizer", () => {
    sessionStorage.setItem(`${PAGE_STATE_PREFIX}1:bad`, "{not-json");
    sessionStorage.setItem(`${PAGE_STATE_PREFIX}1:wrong`, JSON.stringify({ page: -5 }));
    const store = createAccountPageStore("1");
    expect(store.read("bad", { page: 1 })).toEqual({ page: 1 });
    expect(
      store.read("wrong", { page: 1 }, (raw, fb) => {
        const candidate = (raw as { page?: unknown })?.page;
        return typeof candidate === "number" && candidate > 0 ? { page: candidate } : fb;
      }),
    ).toEqual({ page: 1 });
  });

  it("keeps null-account store in memory only without touching sessionStorage", () => {
    const store = createAccountPageStore(null);
    store.write("test.slot", { ok: true });
    expect(store.read("test.slot", { ok: false })).toEqual({ ok: true });
    expect(sessionStorage.length).toBe(0);
  });

  it("clears all v1 keys and legacy sessionStorage keys on logout", () => {
    sessionStorage.setItem(`${PAGE_STATE_PREFIX}1:projects.list`, "{}");
    sessionStorage.setItem("trial-list-filters", "{}");
    sessionStorage.setItem("mmos:operating-report-return", "{}");
    sessionStorage.setItem("mmos:operating-report-columns", "[]");
    sessionStorage.setItem("mmos:hr-approval-return-path", "/hr-approvals/types/LEAVE_REQUEST");
    sessionStorage.setItem("mmos.todo-view.category", "INVOICE");
    sessionStorage.setItem("mmos.todo-page.approval.PENDING", '{"page":2,"pageSize":10}');
    sessionStorage.setItem("unrelated-key", "keep");

    clearAllPersistedPageStates();

    expect(sessionStorage.getItem(`${PAGE_STATE_PREFIX}1:projects.list`)).toBeNull();
    expect(sessionStorage.getItem("trial-list-filters")).toBeNull();
    expect(sessionStorage.getItem("mmos:operating-report-return")).toBeNull();
    expect(sessionStorage.getItem("mmos:operating-report-columns")).toBeNull();
    expect(sessionStorage.getItem("mmos:hr-approval-return-path")).toBeNull();
    expect(sessionStorage.getItem("mmos.todo-view.category")).toBeNull();
    expect(sessionStorage.getItem("mmos.todo-page.approval.PENDING")).toBeNull();
    expect(sessionStorage.getItem("unrelated-key")).toBe("keep");
  });
});
