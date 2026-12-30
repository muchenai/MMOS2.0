import { useMonthMutation as useMutation } from "./useMonthMutation";
import { useEffect, useRef, useState } from "react";
import { Alert, Button, Input, Space } from "antd";

import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { monthApi } from "./api";
import { AttendanceTemplateLink } from "./AttendanceTemplateLink";

export function MonthSource({
  ownerId,
  month,
  headers,
  onCreated,
  onDenied,
  onPendingChange,
}: {
  ownerId: number;
  month: string;
  headers: string[];
  onCreated: (id: number) => void;
  onDenied: (error: Error) => void;
  onPendingChange?: (pending: boolean) => void;
}) {
  const [url, setUrl] = useState("");
  const mutation = useMutation(onDenied);
  useEffect(() => {
    onPendingChange?.(mutation.pending);
  }, [mutation.pending, onPendingChange]);
  const attempt = useRef<{ content: string; key: string } | undefined>(
    undefined,
  );
  const submit = () => {
    const body = { owner_pm_id: ownerId, month, source_url: url.trim() };
    const content = JSON.stringify(body);
    if (attempt.current?.content !== content)
      attempt.current = { content, key: createIdempotencyKey() };
    void mutation.run(
      () => monthApi.create({ ...body, idempotency_key: attempt.current!.key }),
      (value) => onCreated(value.id),
    );
  };
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <label className="attendance-source-field">
        飞书出勤表格链接
        <Input
          aria-label="飞书出勤表格链接"
          value={url}
          placeholder="粘贴包含工作表标识的飞书电子表格链接"
          disabled={mutation.pending}
          onChange={(event) => setUrl(event.target.value)}
        />
      </label>
      <AttendanceTemplateLink />
      <details>
        <summary>查看固定 10 列模板要求</summary>
        <p>请复制模板第 3 行（A3:J3），保留列序、星号和单元格内换行。从第 4 行起填写。</p>
        <ol type="A" className="attendance-template-headers">
          {headers.map((header) => <li key={header}>{header}</li>)}
        </ol>
        <p>项目名称不一致、同一项目或部门内工号重复、缺少出勤天数时，整表无法提交。</p>
      </details>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <div className="attendance-submit-actions">
        <Button
          type="primary"
          disabled={!url.trim() || mutation.pending}
          loading={mutation.pending}
          onClick={submit}
        >
          {mutation.pending ? "正在读取出勤表" : "读取并预览出勤表"}
        </Button>
      </div>
    </Space>
  );
}
