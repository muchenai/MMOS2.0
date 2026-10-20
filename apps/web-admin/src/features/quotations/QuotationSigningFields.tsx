import { Form, Input, Select } from "antd";
import { DatePicker } from "@mmos/ui";
import dayjs, { type Dayjs } from "dayjs";
import { ControlledFileUpload } from "../../shared/components/ControlledFileUpload";

export function QuotationSigningFields({ projectId, disabled, onPendingChange, isRequired = () => true }: {
  projectId: number; disabled: boolean; onPendingChange: (pending: boolean) => void; isRequired?: () => boolean;
}) {
  return <>
      <fieldset className="quotation-review-fields"><legend>AIDP 信息 · 选填</legend>
        <Form.Item label="AIDP项目ID" name="aidp_project_id"><Input maxLength={200} placeholder="选填" /></Form.Item>
        <Form.Item label="AIDP子项目ID" name="aidp_subproject_id"><Input maxLength={200} placeholder="选填" /></Form.Item>
      </fieldset>
      <fieldset className="quotation-review-fields"><legend>签单状态</legend>
        <Form.Item label="确认结果" required name="signing_confirmation_result" rules={[
          { validator: (_, value: unknown) => !isRequired() || value ? Promise.resolve() : Promise.reject(new Error("请选择确认结果")) },
          { validator: (_, value: string | undefined) => !isRequired() || !value || value === "CONFIRMED" ? Promise.resolve() : Promise.reject(new Error("仅已确认签单的报价可以通过")) },
        ]}><Select placeholder="请选择" options={[{ value: "CONFIRMED", label: "已确认" }, { value: "NOT_CONFIRMED", label: "未确认" }]} /></Form.Item>
        <Form.Item label="确认时间（北京时间）" required name="signing_confirmed_at"
          getValueProps={(value: string | null | undefined) => ({ value: value ? dayjs(value) : null })}
          getValueFromEvent={(value: Dayjs | null) => value?.format("YYYY-MM-DDTHH:mm") ?? null}
          rules={[{ validator: (_, value: unknown) => !isRequired() || value ? Promise.resolve() : Promise.reject(new Error("请填写确认时间")) }]}>
          <DatePicker format="YYYY-MM-DD HH:mm" showTime={{ format: "HH:mm" }} placeholder="请选择确认时间" />
        </Form.Item>
        <Form.Item className="quotation-review-wide" label="签单凭证" required name="signing_file_id" validateTrigger="onChange" rules={[{ validator: (_, value: unknown) => !isRequired() || value ? Promise.resolve() : Promise.reject(new Error("请上传签单凭证")) }]} extra="上传一份真实凭证：图片不超过 2MB，PDF、DOCX、XLSX 不超过 20MB。">
          <ControlledFileUpload projectId={projectId} purpose="SIGNING" value={null} onChange={() => {}} disabled={disabled} onPendingChange={onPendingChange} />
        </Form.Item>
      </fieldset>
  </>;
}
