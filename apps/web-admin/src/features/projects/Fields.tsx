import { Descriptions, Form, Input, InputNumber, Select } from "antd";
import { ValueTag } from "@mmos/ui";
import { display, safeLink, type Field } from "./fieldDefinitions";

export function FieldInputs({ fields, compact = false }: { fields: Field[]; compact?: boolean }) {
  return fields.map((field) => (
    <Form.Item
      key={field.name}
      name={field.name}
      label={field.label}
      className={compact && field.kind === "long" ? "requirement-field--wide" : undefined}
      normalize={
        field.kind === "date" ? (value: string) => value || null : undefined
      }
      rules={[
        { required: field.required, message: `${field.kind === "select" ? "请选择" : "请填写"}${field.label}` },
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
        <Input.TextArea autoSize={compact ? { minRows: 2 } : undefined} rows={compact ? undefined : 3} maxLength={field.max} />
      ) : field.kind === "number" ? (
        <InputNumber min={1} max={2147483647} precision={0} />
      ) : field.kind === "bool" ? (
        <Select
          allowClear
          options={[
            { value: true, label: "是" },
            { value: false, label: "否" },
          ]}
        />
      ) : field.kind === "select" ? (
        <Select options={field.options} placeholder={`请选择${field.label}`} />
      ) : field.kind === "status" ? (
        <Select
          options={[
            { value: "ACTIVE", label: "启用" },
            { value: "INACTIVE", label: "停用" },
          ]}
        />
      ) : compact && field.kind !== "date" && field.kind !== "url" ? (
        <Input.TextArea autoSize={{ minRows: 1 }} maxLength={field.max} />
      ) : (
        <Input
          type={field.kind === "date" ? "date" : "text"}
          maxLength={field.max}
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
              <ValueTag
                label={String(display(value))}
                detail={field.name === "confidentiality_level" ? "密级仅作标记，不控制访问权限" : typeof value === "string" ? value : undefined}
              />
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
