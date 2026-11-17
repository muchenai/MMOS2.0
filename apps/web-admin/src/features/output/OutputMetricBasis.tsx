import { useEffect, useState } from "react";
import { Alert, Button, Flex, Select, Typography } from "antd";
import { ApiError } from "../projects/api";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { useMutation } from "../projects/useResource";
import { outputApi, type OutputConfig } from "./api";

export function OutputMetricBasis({ config, disabled, onSaved, onDenied, onPendingChange, onDirtyChange }: { config: OutputConfig; disabled: boolean; onSaved: () => void; onDenied: (error: Error) => void; onPendingChange?: (pending: boolean) => void; onDirtyChange?: (dirty: boolean) => void }) {
  const [basis, setBasis] = useState(config.quantity_basis || "OUTPUT");
  const [revoked, setRevoked] = useState(false);
  const mutation = useMutation(onDenied);
  useEffect(() => {
    const revoke = () => setRevoked(true);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, revoke);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, revoke);
  }, []);
  useEffect(() => { onPendingChange?.(mutation.pending); }, [mutation.pending, onPendingChange]);
  useEffect(() => { onDirtyChange?.(basis !== (config.quantity_basis || "OUTPUT")); }, [basis, config.quantity_basis, onDirtyChange]);
  if (!config.metric_version) return null;
  const conflict = mutation.error instanceof ApiError && mutation.error.status === 409;
  return <Flex vertical gap={8} style={{ marginBottom: 20 }}>
    <Typography.Text strong>产量统计口径</Typography.Text>
    <Flex gap={8} wrap>
      <Select aria-label="产量统计口径" value={basis} onChange={setBasis} style={{ minWidth: 180 }}
        disabled={disabled || revoked || mutation.pending || !config.can_edit}
        options={[{ value: "OUTPUT", label: "产出量" }, { value: "EFFECTIVE", label: "有效产量" }]} />
      <Button loading={mutation.pending} disabled={disabled || revoked || !config.can_edit || conflict || basis === (config.quantity_basis || "OUTPUT")}
        onClick={() => void mutation.run(() => outputApi.metricBasis(config.project_id, { version: config.metric_version, quantity_basis: basis }), onSaved)}>保存统计口径</Button>
    </Flex>
    <Typography.Text type="secondary">用于项目详情的产量与人效统计。</Typography.Text>
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} action={conflict && <Button onClick={onSaved}>刷新配置</Button>} />}
  </Flex>;
}
