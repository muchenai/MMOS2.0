import { Alert, Button, Modal } from "antd";
import { useState } from "react";
import { useMutation } from "../../shared/resource";
import { trialApi } from "./api";
import type { TrialActionProps } from "./TrialResultForm";

export function TrialRetrospectiveComplete({
  trial,
  onSaved,
  onDenied,
}: TrialActionProps) {
  const [open, setOpen] = useState(false);
  const mutation = useMutation(onDenied);
  return (
    <>
      <Button onClick={() => setOpen(true)}>完成复盘</Button>
      <Modal
        title="确认完成试标复盘？"
        open={open}
        okText="确认完成"
        cancelText="取消"
        okButtonProps={{ loading: mutation.pending }}
        cancelButtonProps={{ disabled: mutation.pending }}
        closable={!mutation.pending}
        maskClosable={!mutation.pending}
        keyboard={!mutation.pending}
        onCancel={() => {
          if (!mutation.pending) setOpen(false);
        }}
        onOk={() =>
          void mutation.run(
            () => trialApi.completeRetrospective(trial.trial_id, trial.version),
            (next) => {
              setOpen(false);
              onSaved(next);
            },
          )
        }
      >
        <p>
          请确认已核对失败原因、经验总结和改进措施。完成后试标将关闭，不能再纠正结果。
        </p>
        {mutation.error && (
          <Alert type="error" showIcon title={mutation.error.message} />
        )}
      </Modal>
    </>
  );
}
