import { useState } from "react";
import { Alert, Button, Input, Modal, Space, Descriptions, Typography } from "antd";
import { useResource } from "../projects/useResource";
import { hrApi, type LocalTrainingAction, type LocalTrainingRow } from "./api";

const assessmentLabels = {
  day_one_eliminated: "首日淘汰",
  day_two_eliminated: "次日淘汰",
  day_two_reserve: "培训储备",
} as const;
type Assessment = keyof typeof assessmentLabels;

export function LocalCandidateTraining({ candidateId, candidateName, close }: {
  candidateId: number;
  candidateName: string;
  close: () => void;
}) {
  const state = useResource(hrApi.localTrainingCandidates, { preserveDataOnReload: true });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [assessment, setAssessment] = useState<{ row: LocalTrainingRow; action: Assessment }>();
  const [input, setInput] = useState("");
  const reserve = assessment?.action === "day_two_reserve";
  const validInput = reserve ? Boolean(input.trim()) : /^(?:[01](?:\.\d)?|2(?:\.0)?)$/.test(input.trim());

  function startAssessment(row: LocalTrainingRow, action: Assessment) {
    setError("");
    setInput("");
    setAssessment({ row, action });
  }

  async function submit(row: LocalTrainingRow, body: LocalTrainingAction) {
    setBusy(true);
    setError("");
    try {
      await hrApi.recordLocalTrainingAction(row.id, body);
      setAssessment(undefined);
      state.reload();
    } catch {
      setError("操作失败，请核对招聘编号或当前账号权限。");
    } finally {
      setBusy(false);
    }
  }

  const disabled = busy || state.loading;
  const row = state.data?.find(item => item.id === candidateId);
  const completed = row && (row.onboarding_id || row.day_two_outcome || row.day_one_outcome === "eliminated");
  const phase = completed ? "评定结果" : row?.day_one_passed ? "次日评定" : "首日评定";
  return <Modal open width={560} title={`培训评定 · ${candidateName}`} onCancel={() => { if (!busy) close(); }} footer={null}>
    {((error && !assessment) || state.error) && <Alert type="error" title={error || "无法读取培训记录"} />}
    {!row && !state.error && <Typography.Text>{state.loading ? "正在读取培训记录…" : "当前培训记录不可用"}</Typography.Text>}
    {row && <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
      <Descriptions size="small" column={1} items={[
        { key: "number", label: "招聘编号", children: row.recruitment_number || "未填写" },
        { key: "verified", label: "编号状态", children: row.number_verified ? "已核验" : "待核验" },
      ]} />
      <Typography.Title level={5}>{phase}</Typography.Title>
      {completed ? <>
        <Alert type={row.onboarding_id ? "success" : "info"} showIcon
          title={row.onboarding_id ? "两天培训已通过" : row.day_two_outcome === "reserve" ? "培训储备" : row.day_two_outcome === "eliminated" ? "次日淘汰" : "首日淘汰"}
          description={row.subsidy_days != null ? `补贴 ${row.subsidy_days} 天，应发 ${row.subsidy_amount} 元` : row.reserve_requirement} />
        {row.onboarding_id && <Button type="primary" href={`/hr/onboarding/${row.onboarding_id}`}>查看入职清单</Button>}
      </> : <>
        <Typography.Text type="secondary">{row.day_one_passed
          ? "首日已通过。已有次日结论时可以登记，也可以关闭后继续。"
          : "请按实际培训结果登记首日结论。"}</Typography.Text>
        {row.can_edit && !state.error && <>
          {row.day_one_passed && row.can_create_onboarding && !row.number_verified &&
            <Alert type="info" title={row.recruitment_number ? "核验招聘编号后，可登记次日通过。" : "请在候选人办理弹窗补录招聘编号，再登记次日通过。"}
              action={row.recruitment_number && <Button disabled={disabled} onClick={() => void submit(row, { action: "verify" })}>核验招聘编号</Button>} />}
          <Space wrap>
            {row.day_one_passed ? <>
              {row.can_create_onboarding && <Button disabled={disabled || !row.number_verified}
                onClick={() => void submit(row, { action: "day_two" })}>次日通过</Button>}
              <Button disabled={disabled} onClick={() => startAssessment(row, "day_two_eliminated")}>次日淘汰</Button>
              <Button disabled={disabled} onClick={() => startAssessment(row, "day_two_reserve")}>培训储备</Button>
            </> : <>
              <Button disabled={disabled} onClick={() => void submit(row, { action: "day_one" })}>首日通过</Button>
              <Button disabled={disabled} onClick={() => startAssessment(row, "day_one_eliminated")}>首日淘汰</Button>
            </>}
          </Space>
        </>}
      </>}
    </Space>}
    {assessment && <Modal open title={assessmentLabels[assessment.action]} confirmLoading={busy}
      okText="保存评定" okButtonProps={{ disabled: !validInput }}
      onCancel={() => { if (!busy) { setAssessment(undefined); setError(""); } }}
      onOk={() => void submit(assessment.row, reserve
        ? { action: assessment.action, reserve_requirement: input.trim() }
        : { action: assessment.action, subsidy_days: input.trim() })}>
      {error && <Alert type="error" title={error} />}
      {reserve
        ? <Input value={input} onChange={event => setInput(event.target.value)}
            aria-label="分流要求" placeholder="填写分流要求" maxLength={200} />
        : <Input value={input} onChange={event => setInput(event.target.value)} inputMode="decimal"
            aria-label="实际补贴天数" placeholder="填写 0 到 2 天，最多一位小数" maxLength={8} />}
    </Modal>}
  </Modal>;
}
