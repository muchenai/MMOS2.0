import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { FileUploadButton } from "./FileUploadButton";

describe("FileUploadButton", () => {
  it("hides the native file input behind an Ant Design upload button and handles selection + clear", () => {
    const onFileChange = vi.fn();
    const onClear = vi.fn();
    const { container, rerender } = render(
      <FileUploadButton
        id="demo-upload"
        ariaLabel="上传测试文件"
        accept=".xlsx"
        placeholder="支持 .xlsx 格式"
        onFileChange={onFileChange}
        onClear={onClear}
      />,
    );

    expect(container.querySelector(".ant-upload-wrapper")).not.toBeNull();
    const input = screen.getByLabelText("上传测试文件") as HTMLInputElement;
    expect(input.type).toBe("file");
    expect(input).toHaveAttribute("hidden");
    expect(input).toHaveStyle({ display: "none" });
    expect(screen.getByText("支持 .xlsx 格式")).toBeInTheDocument();

    const clickSpy = vi.spyOn(input, "click").mockImplementation(() => {});
    fireEvent.click(screen.getByRole("button", { name: "选择文件" }));
    expect(clickSpy).toHaveBeenCalledTimes(1);

    const file = new File(["content"], "statement.xlsx", {
      type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    });
    fireEvent.change(input, { target: { files: [file] } });
    expect(onFileChange).toHaveBeenCalledWith(file, expect.any(Object));

    rerender(
      <FileUploadButton
        id="demo-upload"
        ariaLabel="上传测试文件"
        accept=".xlsx"
        fileName={file.name}
        onFileChange={onFileChange}
        onClear={onClear}
      />,
    );

    expect(screen.getByText("statement.xlsx")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "重新选择文件" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "清除已选文件" }));
    expect(onClear).toHaveBeenCalledTimes(1);
  });
});
