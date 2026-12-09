import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { ControlledSearchInput } from "./ControlledSearchInput";

function Harness({ onSearch }: { onSearch: (v: string) => void }) {
  const [value, setValue] = useState("initial");
  return (
    <>
      <ControlledSearchInput
        aria-label="搜索"
        value={value}
        onSearch={(next) => {
          setValue(next);
          onSearch(next);
        }}
      />
      <button onClick={() => setValue("")}>ExternalReset</button>
    </>
  );
}

describe("ControlledSearchInput", () => {
  it("displays restored value, trims on submit, and syncs on external reset", () => {
    const spy = vi.fn();
    render(<Harness onSearch={spy} />);
    const input = screen.getByRole("searchbox", { name: "搜索" });
    expect(input).toHaveValue("initial");

    fireEvent.change(input, { target: { value: "  abc  " } });
    fireEvent.keyDown(input, { key: "Enter", code: "Enter", keyCode: 13 });
    expect(spy).toHaveBeenCalledWith("abc");
    expect(input).toHaveValue("abc");

    fireEvent.click(screen.getByText("ExternalReset"));
    expect(input).toHaveValue("");
  });
});
