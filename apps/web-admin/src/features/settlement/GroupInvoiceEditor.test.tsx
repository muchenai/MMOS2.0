import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { GroupInvoiceEditor } from "./GroupInvoiceEditor";
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
it("retires historical group invoice writes without loading a finance editor", () => {
  render(<GroupInvoiceEditor groupId={3} onChanged={vi.fn()} onDenied={vi.fn()} />);
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
  expect(get).not.toHaveBeenCalled();
  expect(post).not.toHaveBeenCalled();
});
