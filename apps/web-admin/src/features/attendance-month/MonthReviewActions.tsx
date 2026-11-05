import { useState } from "react";
import { Alert, Button, Input, Space } from "antd";
export function MonthReviewActions({
  pending,
  onReview,
}: {
  pending: boolean;
  onReview: (decision: "APPROVE" | "RETURN", reason: string) => void;
}) {
  const [reason, setReason] = useState(""),
    [validation, setValidation] = useState("");
  const act = (decision: "APPROVE" | "RETURN") => {
    if (decision === "RETURN" && !reason.trim()) {
      setValidation("请填写驳回原因");
      return;
    }
    onReview(decision, reason.trim());
  };
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Alert
        type="info"
        title="本次新增、修改和已确认移除统一审核；审核前保持原有效数据。人事只核对和决定，不修改业务字段。"
      />
      <label>
        人事核对意见
        <Input.TextArea
          aria-label="人事核对意见"
          value={reason}
          maxLength={1000}
          rows={3}
          disabled={pending}
          onChange={(event) => {
            setReason(event.target.value);
            setValidation("");
          }}
        />
      </label>
      {validation && <Alert type="error" title={validation} />}
      <Space>
        <Button
          type="primary"
          loading={pending}
          disabled={pending}
          onClick={() => act("APPROVE")}
        >
          通过本次变更
        </Button>
        <Button
          danger
          loading={pending}
          disabled={pending}
          onClick={() => act("RETURN")}
        >
          驳回本次变更
        </Button>
      </Space>
    </Space>
  );
}
