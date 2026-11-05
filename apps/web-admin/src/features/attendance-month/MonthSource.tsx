import { useMonthMutation as useMutation } from "./useMonthMutation";
import { useRef, useState } from "react";
import { Alert, Button, Input, Space } from "antd";

import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { monthApi } from "./api";
export function MonthSource({
  ownerId,
  month,
  onCreated,
  onDenied,
}: {
  ownerId: number;
  month: string;
  onCreated: (id: number) => void;
  onDenied: (error: Error) => void;
}) {
  const [url, setUrl] = useState("");
  const mutation = useMutation(onDenied);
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
      <Alert
        type="info"
        title="整表归属当前选择的 PM 和统计月。项目和部门可在同表提报；源表“项目负责人”仅作原值留存。次月 3 日含当天按时，之后的上月变更统一人事审核。"
      />
      <label>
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
          列名必须完全一致，列顺序可调整。项目编号为空时按标准部门/交付线核验，备注填写工作内容。缺失天数不会按零处理。
        </p>
      </details>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <Button
        type="primary"
        disabled={!url.trim() || mutation.pending}
        loading={mutation.pending}
        onClick={submit}
      >
        读取并预览出勤表
      </Button>
    </Space>
  );
}
