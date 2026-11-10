import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Form, Input, Pagination, Select, Space, Typography } from "antd";
import { ApiError } from "../projects/api";
import { useResource } from "../projects/useResource";
import { moneyRules } from "../settlement/validation";
import { cashApi, type CashTarget } from "./cashApi";
import type { CashAllocationValues } from "./cashAllocationInputs";

function targetLabel(target: CashTarget): string {
  return [target.label, target.project_name, target.available_amount == null ? null : `待关联 ${target.available_amount} ${target.currency}`].filter(Boolean).join(" · ");
}

export function CashBusinessAllocations({ direction, disabled, onDenied }: { direction: "income" | "expense"; disabled: boolean; onDenied?: (error: Error) => void }) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const form = Form.useFormInstance();
  const selected = Form.useWatch("allocations", form) as CashAllocationValues[] | undefined;
  const state = useResource(useCallback((signal: AbortSignal) => cashApi.targets({ direction, search, offset: (page - 1) * 20, limit: 20 }, signal), [direction, search, page]), { refreshOnPermissionsChanged: true });
  useEffect(() => {
    if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied?.(state.error);
  }, [state.error, onDenied]);
  const options = (state.data?.items ?? []).map(target => ({ value: `${target.kind}:${target.id}`, label: targetLabel(target) }));
  return <section aria-label="业务关联" className="cash-business-allocations">
    <Typography.Title level={5}>业务关联</Typography.Title>
    <Typography.Paragraph type="secondary">{direction === "income" ? "选择已开票记录的验收明细，填写本次关联金额。合票按各验收手工分配。" : "选择已读取的人民币项目付款、费用报销、对公付款或借款审批。"}</Typography.Paragraph>
    {state.error && <Alert type="error" title={state.error.message} action={<Button onClick={state.reload}>重新读取业务</Button>} />}
    <Form.List name="allocations" rules={[{ validator: async (_, rows) => { if (!rows?.length) throw new Error("请至少添加一条业务关联"); } }]}>{(fields, { add, remove }, { errors }) => <>
      {fields.map(field => <div className="cash-allocation" key={field.key}>
        <Form.Item name={[field.name, "target"]} label="关联业务" rules={[{ required: true, message: "请选择关联业务" }]}>
          <Select labelInValue showSearch filterOption={false} loading={state.loading} disabled={disabled || Boolean(state.error)} placeholder="输入发票、验收或审批关键词查找" onSearch={value => { setSearch(value); setPage(1); }}
            options={options.map(option => ({ ...option, disabled: selected?.some((line, index) => index !== field.name && line.target?.value === option.value) }))}
            notFoundContent={state.loading ? "正在读取业务…" : "暂无可关联业务，可修改关键词查找"}
            popupRender={menu => <>{menu}{state.data && state.data.total > 20 && <Pagination simple size="small" current={page} total={state.data.total} pageSize={20} showSizeChanger={false} onChange={setPage} style={{ padding: 8 }} />}</>} />
        </Form.Item>
        <div className="cash-allocation-amount"><Form.Item name={[field.name, "amount"]} label="本次关联金额（CNY）" rules={moneyRules}><Input inputMode="decimal" disabled={disabled} /></Form.Item>
          <Button disabled={disabled} onClick={() => remove(field.name)}>移除暂存关联</Button></div>
      </div>)}
      <Form.ErrorList errors={errors} />
      <Button disabled={disabled || fields.length >= 200} onClick={() => add()}>添加业务关联</Button>
    </>}</Form.List>
    <Space style={{ marginTop: 12 }}><Typography.Text type="secondary">可保留部分未关联金额，之后从明细追加关联。</Typography.Text></Space>
  </section>;
}
