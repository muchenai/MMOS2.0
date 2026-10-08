import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { AssignmentButton } from "./AssignmentButton";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });

it("loads assignment context without requesting over 100 people", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/assignments") ? { person_id: 7, items: [] } : { departments: [], positions: [], managers: [] })));
  render(<AppProviders><AssignmentButton person={{ id: 7, name: "员工" }} canHistory canChange /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "任职管理" }));
  expect(await screen.findByRole("dialog", { name: /员工 · 任职管理/ })).toBeInTheDocument();
  await screen.findByRole("button", { name: "保存任职" });
  await waitFor(() => expect(get.mock.calls.some(([path, request]) => String(path) === "/api/v1/hr/people" && request?.params?.query?.limit > 100)).toBe(false));
});
