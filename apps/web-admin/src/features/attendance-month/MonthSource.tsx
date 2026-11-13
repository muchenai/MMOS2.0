import { useMonthMutation as useMutation } from "./useMonthMutation";
import { useEffect, useRef, useState } from "react";
import { Alert, Button, Input, Space } from "antd";

import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { monthApi } from "./api";
export function MonthSource({
  ownerId,
  month,
  onCreated,
  onDenied,
  onPendingChange,
}: {
  ownerId: number;
  month: string;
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
      <details>
        <summary>查看固定 11 列模板要求</summary>
        <p>
          员工编号、成员、员工类型（线上/线下）、工资天数、出勤总天数、提成/绩效（特殊项目，非人事核算）、项目负责人、项目编号、项目名称、其他额外发放金额（如有，请在列备注）、备注。
        </p>
        <p>
          列名须一致，顺序不限。项目编号为空时核验标准部门/交付线，备注须填工作内容；缺失天数不计为零。
        </p>
      </details>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <div className="attendance-submit-actions">
        <Button
          type="primary"
          disabled={!url.trim() || mutation.pending}
          loading={mutation.pending}
          onClick={submit}
        >
          读取并预览出勤表
        </Button>
      </div>
    </Space>
  );
}
