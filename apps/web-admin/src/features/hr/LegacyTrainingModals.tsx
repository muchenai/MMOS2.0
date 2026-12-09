import { Alert, Input, Modal } from "antd";
import {
  LEGACY_DAY_NAMES,
  isValidLegacySubsidyInput,
  type LegacyTrainingDay,
} from "./trainingModalHelpers";

export function LegacyTrainingConfirmModal({
  day,
  busy,
  error,
  onCancel,
  onConfirm,
}: {
  day: LegacyTrainingDay;
  busy: boolean;
  error?: string;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  return (
    <Modal
      open
      centered
      title={`确认第${LEGACY_DAY_NAMES[day]}天评定通过`}
      confirmLoading={busy}
      okText="确认通过"
      cancelText="再想想"
      onCancel={() => {
        if (!busy) onCancel();
      }}
      onOk={onConfirm}
    >
      {error && <Alert type="error" title={error} />}
      <Alert
        type="info"
        showIcon
        title="通过后将办理入职清单；如需修改需要走更正流程。"
        description={`请确认第${LEGACY_DAY_NAMES[day]}天实际培训结果为通过。`}
      />
    </Modal>
  );
}

export function LegacyTrainingEliminateModal({
  day,
  input,
  onInputChange,
  busy,
  error,
  onCancel,
  onConfirm,
}: {
  day: LegacyTrainingDay;
  input: string;
  onInputChange: (value: string) => void;
  busy: boolean;
  error?: string;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const validInput = isValidLegacySubsidyInput(input);
  return (
    <Modal
      open
      centered
      title={`第${LEGACY_DAY_NAMES[day]}天不通过 · 核定补贴`}
      confirmLoading={busy}
      okText="保存评定"
      okButtonProps={{ disabled: !validInput }}
      onCancel={() => {
        if (!busy) onCancel();
      }}
      onOk={onConfirm}
    >
      {error && <Alert type="error" title={error} />}
      <Input
        value={input}
        onChange={(event) => onInputChange(event.target.value)}
        inputMode="decimal"
        aria-label="实际补贴天数"
        placeholder="填写 0 到 3 天，最多一位小数"
        maxLength={8}
      />
    </Modal>
  );
}
