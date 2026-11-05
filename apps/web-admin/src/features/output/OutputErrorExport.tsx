import { useEffect, useRef } from "react";
import { Alert, Button } from "antd";
import type { Schema } from "../projects/api";
import { useMutation } from "../projects/useResource";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { outputApi } from "./api";
import { diagnosticCategories, diagnosticLocation } from "./diagnostics";
import { outputError } from "./presentation";

function csvCell(value: string) {
  const safe = /^[\s]*[=+\-@]/.test(value) ? `'${value}` : value;
  return `"${safe.replaceAll('"', '""')}"`;
}

export function OutputErrorExport({ job, category, field, onDenied }: {
  job: Schema["OutputJobOut"];
  category: string;
  field: string;
  onDenied: (error: Error) => void;
}) {
  const controller = useRef<AbortController | null>(null);
  const mutation = useMutation(onDenied);
  useEffect(() => {
    const cancel = () => controller.current?.abort();
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, cancel);
    return () => {
      cancel();
      window.removeEventListener(PERMISSIONS_CHANGED_EVENT, cancel);
    };
  }, [job.id, category, field]);

  async function collect() {
    const request = new AbortController();
    controller.current = request;
    const lines = [["位置", "类别", "字段", "来源值", "原因", "预期格式", "修复建议"]];
    let offset = 0;
    let total = 1;
    while (offset < total) {
      const detail = await outputApi.job(job.id, offset, request.signal, true, category, field);
      request.signal.throwIfAborted();
      if (detail.job.version !== job.version || detail.job.status !== job.status) {
        throw new Error("任务状态已变化，请刷新后重新导出。");
      }
      total = detail.error_count;
      if (!detail.errors.length && offset < total) throw new Error("异常清单已变化，请刷新后重新导出。");
      for (const row of detail.errors) {
        const issues = row.issues?.length ? row.issues : [{ code: row.code, category: "other", field: "", source_value: "", expected: "", advice: "" }];
        for (const issue of issues) {
          if ((category && issue.category !== category) || (field && issue.field !== field)) continue;
          lines.push([diagnosticLocation(row), diagnosticCategories[issue.category] || issue.category, issue.field, issue.source_value, outputError(issue.code), issue.expected, issue.advice]);
        }
      }
      offset += detail.errors.length;
    }
    request.signal.throwIfAborted();
    return new Blob(["\uFEFF", lines.map(row => row.map(csvCell).join(",")).join("\r\n")], { type: "text/csv;charset=utf-8" });
  }

  return <>
    <Button loading={mutation.pending} disabled={["QUEUED", "RUNNING"].includes(job.status)} onClick={() => {
      void mutation.run(collect, blob => {
        if (controller.current?.signal.aborted) return;
        const url = URL.createObjectURL(blob);
        const anchor = document.createElement("a");
        anchor.href = url;
        anchor.download = `output-job-${job.id}-errors.csv`;
        anchor.click();
        URL.revokeObjectURL(url);
      });
    }}>导出异常清单</Button>
    {mutation.error && mutation.error.name !== "AbortError" && <Alert showIcon type="error" title={mutation.error.message} />}
  </>;
}
