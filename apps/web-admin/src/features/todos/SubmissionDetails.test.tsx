import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { SubmissionDetails } from "./SubmissionDetails";
import { SubprojectInheritance } from "../projects/SubprojectInheritance";

it("omits the removed ordinary field without hiding the real child parent snapshot", () => {
  const { unmount } = render(<SubmissionDetails snapshot={{ project_name: "普通项目", main_project_name: "旧手填值" }} quotation={false} />);
  expect(screen.getByText("普通项目")).toBeInTheDocument();
  expect(screen.queryByText("主项目名称")).not.toBeInTheDocument();
  expect(screen.queryByText("旧手填值")).not.toBeInTheDocument();
  unmount();
  render(<SubprojectInheritance snapshot={{ main_project_name: "提交时的真实主项目" }} />);
  expect(screen.getByText("提交时的真实主项目")).toBeInTheDocument();
});
