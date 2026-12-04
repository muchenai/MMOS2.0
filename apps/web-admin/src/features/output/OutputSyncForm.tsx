import { reasonTextAreaProps } from "@mmos/ui";
import { useEffect, useRef, useState } from "react";
import { Alert, Button, Form, Input } from "antd";
import type { Schema } from "../projects/api";
import { ApiError } from "../projects/api";
import { useMutation } from "../projects/useResource";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { outputApi } from "./api";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
export function OutputSyncForm({
  project,
  defaultDates,
  onAccepted,
  onDenied,
  onRefresh,
}: {
  project: Schema["OutputProjectDetail"];
  defaultDates?: [string, string];
  onAccepted: (job: Schema["OutputJobOut"]) => void;
  onDenied: (error: Error) => void;
  onRefresh: () => void;
}) {
  const [from, setFrom] = useState(
    defaultDates?.[0] || project.recent_date_from,
  );
  const [to, setTo] = useState(defaultDates?.[1] || project.today);
  const [reason, setReason] = useState("");
  const [validation, setValidation] = useState("");
  const intent = useRef<{ payload: string; key: string } | undefined>(
    undefined,
  );
  const generation = useRef(0);
  const mutation = useMutation(onDenied);
  useEffect(() => {
    const current = generation;
    const clear = () => {
      current.current++;
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => {
      current.current++;
      window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    };
  }, []);
  const old = from < project.recent_date_from;
  const submit = () => {
    if (!from || !to) {
      setValidation("请选择开始和结束日期");
      return;
    }
    if (to < from) {
      setValidation("结束日期不能早于开始日期");
      return;
    }
    if (from > project.today || to > project.today) {
      setValidation("不能选择未来日期");
      return;
    }
    setValidation("");
    const body = {
      version: project.source_version,
      date_from: from,
      date_to: to,
      reason: reason.trim(),
    };
    const payload = JSON.stringify([project.project_id, body]);
    if (intent.current?.payload !== payload)
      intent.current = { payload, key: createIdempotencyKey() };
    const token = generation.current;
    void mutation.run(
      () =>
        outputApi.sync(project.project_id, {
          ...body,
          idempotency_key: intent.current!.key,
        }),
      (job) => {
        if (token === generation.current) onAccepted(job);
      },
    );
  };
  return (
    <Form layout="vertical" disabled={mutation.pending}>
      <Alert
        type="info"
        showIcon
        title={`最近 15 个自然日：${project.recent_date_from} 至 ${project.today}（上海时间，含首尾）`}
        style={{ marginBottom: 16 }}
      />
      <Form.Item label="开始日期">
        <Input
          aria-label="开始日期"
          type="date"
          value={from}
          max={project.today}
          onChange={(event) => setFrom(event.target.value)}
        />
      </Form.Item>
      <Form.Item label="结束日期">
        <Input
          aria-label="结束日期"
          type="date"
          value={to}
          max={project.today}
          onChange={(event) => setTo(event.target.value)}
        />
      </Form.Item>
      {old && (
        <Alert
          type="warning"
          showIcon
          title={
            project.can_bypass_backfill
              ? "已获直接补采权限，历史日期将直接同步。"
              : "包含历史日期，需要 PMO 审核通过后同步。"
          }
          style={{ marginBottom: 16 }}
        />
      )}
      <Form.Item label="同步说明">
        <Input.TextArea
          aria-label="同步说明"
          {...reasonTextAreaProps}
          rows={3}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
        />
      </Form.Item>
      {validation && <Alert type="error" title={validation} />}
      {mutation.error && (
        <Alert
          type="error"
          showIcon
          title={
            mutation.error instanceof ApiError && mutation.error.message
              ? mutation.error.message
              : "同步未完成，请检查日期、来源状态和网络后重试。"
          }
          action={
            mutation.error instanceof ApiError &&
            mutation.error.status === 409 ? (
              <Button onClick={onRefresh}>刷新状态</Button>
            ) : undefined
          }
        />
      )}
      <Button
        aria-label={
          old && !project.can_bypass_backfill ? "申请历史补采" : "开始同步"
        }
        type="primary"
        disabled={mutation.pending}
        loading={mutation.pending}
        onClick={submit}
      >
        {old && !project.can_bypass_backfill ? "申请历史补采" : "开始同步"}
      </Button>
    </Form>
  );
}
