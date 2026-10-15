import { fireEvent } from "@testing-library/react";

/** Commit typed calendar text as a user would; AntD does not commit on change alone. */
export function fillDateInput(input: HTMLElement, value: string) {
  fireEvent.change(input, { target: { value } });
  fireEvent.keyDown(input, { key: "Enter", code: "Enter" });
  fireEvent.blur(input);
}
