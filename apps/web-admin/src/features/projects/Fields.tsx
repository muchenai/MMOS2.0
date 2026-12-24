import { Descriptions, Form, Input, InputNumber, Select } from "antd";
import { DateInput, DatePicker } from "@mmos/ui";
import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";
import timezone from "dayjs/plugin/timezone";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { display, safeLink, type Field } from "./fieldDefinitions";

dayjs.extend(utc);
dayjs.extend(timezone);

function DeadlinePicker({ value, onChange, id }: {
  value?: string | null; onChange?: (value: string | null) => void; id?: string;
}) {
  return <DatePicker id={id} value={value ? dayjs(value).tz("Asia/Shanghai") : null}
    format="YYYY-MM-DD HH:mm" showTime={{ format: "HH:mm" }}
    placeholder="选择日期和小时" style={{ width: "100%" }}
    onChange={(date) => onChange?.(date ? dayjs.tz(date.format("YYYY-MM-DD HH:mm"), "Asia/Shanghai").format() : null)} />;
}

export function FieldInputs({ fields, compact = false, rejectBlankText = false, prefix }: { fields: Field[]; compact?: boolean; rejectBlankText?: boolean; prefix?: string }) {
  return fields.map((field) => (
    <Form.Item
      key={field.name}
      name={prefix ? [prefix, field.name] : field.name}
      label={field.label}
      extra={field.kind === "datetime" ? "北京时间；留空不限制。到期仅下架未承接需求。" : undefined}
      className={compact && (field.kind === "long" || field.kind === "url") ? "requirement-field--wide" : undefined}
      normalize={
        field.kind === "date" ? (value: string) => value || null : undefined
      }
      rules={[
        { required: field.required,
          ...(rejectBlankText && field.required && (!field.kind || field.kind === "text" || field.kind === "long") ? { whitespace: true } : {}),
          message: `${field.kind === "select" ? "请选择" : "请填写"}${field.label}` },
        ...(field.kind === "select"
          ? [{
              validator: (_: unknown, value: unknown) =>
                value == null || value === "" || field.options?.some((option) => option.value === value)
                  ? Promise.resolve()
                  : Promise.reject(new Error(`请选择有效的${field.label}`)),
            }]
          : []),
        ...(field.kind === "url"
          ? [
              {
                validator: (_: unknown, value: string) =>
                  !value || safeLink(value)
                    ? Promise.resolve()
                    : Promise.reject(new Error("文档链接仅支持 http 或 https")),
              },
            ]
          : []),
      ]}
    >
      {field.kind === "long" ? (
        <Input.TextArea autoSize={compact ? { minRows: 2 } : undefined} rows={compact ? undefined : 3} maxLength={field.max} placeholder={field.placeholder} />
      ) : field.kind === "datetime" ? (
        <DeadlinePicker />
      ) : field.kind === "date" ? (
        <DateInput />
      ) : field.kind === "number" ? (
        <InputNumber min={1} max={2147483647} precision={0} placeholder={field.placeholder} style={{ width: "100%" }} />
      ) : field.kind === "bool" ? (
        <Select
          allowClear
          placeholder={`请选择是否${field.label}`}
          options={[
            { value: true, label: "是" },
            { value: false, label: "否" },
          ]}
        />
      ) : field.kind === "select" ? (
        <Select allowClear={!field.required} options={field.options} placeholder={`请选择${field.label}`} />
      ) : field.kind === "status" ? (
        <Select
          options={[
            { value: "ACTIVE", label: "启用" },
            { value: "INACTIVE", label: "停用" },
          ]}
        />
      ) : compact && field.kind !== "url" ? (
        <Input.TextArea autoSize={{ minRows: 1 }} maxLength={field.max} placeholder={field.placeholder} />
      ) : (
        <Input
          maxLength={field.max}
          placeholder={field.placeholder}
        />
      )}
    </Form.Item>
  ));
}
export function FieldDetails({
  fields,
  values,
}: {
  fields: Field[];
  values: object;
}) {
  const record = values as Record<string, unknown>;
  return (
    <Descriptions
      bordered
      column={{ xs: 1, sm: 2 }}
      items={fields.map((field) => {
        const value = record[field.name];
        return {
          key: field.name,
          label: field.label,
          children:
            (field.name === "business_type" || field.name === "confidentiality_level") ? (
              <EnumTag domain={field.name === "confidentiality_level" ? "security" : "businessType"} value={typeof value === "string" ? value : null} />
            ) : field.kind === "url" &&
            typeof value === "string" &&
            safeLink(value) ? (
              <a href={value} target="_blank" rel="noopener noreferrer">
                打开文档
              </a>
            ) : (
              display(value)
            ),
        };
      })}
    />
  );
}
