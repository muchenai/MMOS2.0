import { CustomerContactFields } from "./CustomerContactFields";
import { Form, Input, Select, Typography } from "antd";
import { DateInput } from "@mmos/ui";
import dayjs from "dayjs";
import { RemoteSelect } from "./RemoteSelect";
import { RemoteMultiSelect } from "./RemoteMultiSelect";
import { securityOptions } from "./fieldDefinitions";
import { options } from "./api";
import { applicationRoleFields, roleDisplay, rolePeople } from "./applicationFieldDefinitions";

export function ApplicationBusinessFields({ snapshot, applicationId, editable = true, peopleInherited = false, loadPeople, loadCustomers, pending = false, required = true, securityLevelRequired = false, tagMaxLength = 200 }: {
  snapshot: Record<string, unknown>; applicationId?: number; editable?: boolean; peopleInherited?: boolean; pending?: boolean;
  required?: boolean; securityLevelRequired?: boolean; tagMaxLength?: number;
  loadPeople: typeof options; loadCustomers?: typeof options;
}) {
  const today = dayjs(new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date()));
  const minDate = today.subtract(2, "year");
  const maxDate = today.add(2, "year");
  const canEditPeople = editable && !peopleInherited;
  return <>
    {editable ? <Form.Item name="customer_id" label="客户" rules={[{ required, message: "请选择客户" }]}>
      <RemoteSelect kind="customers" loadOptions={loadCustomers} initialLabel={String(snapshot.customer_name ?? "")} disabled={pending} />
    </Form.Item> : <Form.Item label="客户"><Input value={String(snapshot.customer_name ?? "—")} disabled /></Form.Item>}
    <CustomerContactFields snapshot={snapshot} applicationId={applicationId} customerId={typeof snapshot.customer_id === "number" ? snapshot.customer_id : undefined} editable={editable} disabled={pending} />
    <Form.Item name="task_type" label="任务类型" rules={[{ required, whitespace: true, message: "请填写任务类型" }]}><Input maxLength={100} placeholder="例如：文本标注、语音质检、视频评测" /></Form.Item>
    <Form.Item name="start_date" label="起始日期" extra="可选择今天前后两年以内的日期" rules={[{ required, message: "请选择起始日期" }, { validator: (_, value) => !value || (dayjs(value).isValid() && !dayjs(value).isBefore(minDate, "day") && !dayjs(value).isAfter(maxDate, "day")) ? Promise.resolve() : Promise.reject(new Error("起始日期只能选择今天前后两年以内的日期")) }]}><DateInput minDate={minDate} maxDate={maxDate} className="application-start-date" placeholder="请选择起始日期" allowClear showNow /></Form.Item>
    <Form.Item name="terminal" label="终端"><Input maxLength={200} placeholder="例如：Web 端、iOS / Android、桌面端" /></Form.Item>
    <Form.Item name="security_level" label="密级" rules={[
      { required: securityLevelRequired, message: "请选择密级" },
      { validator: (_, value) => !value || securityOptions.some(option => option.value === value) ? Promise.resolve() : Promise.reject(new Error("请选择 L1、L2、L3 或 L4")) },
    ]}>
      <Select allowClear options={securityOptions} placeholder="请选择密级" />
    </Form.Item>
    <Typography.Title level={5} className="application-role-heading">人员分工</Typography.Title>
    {applicationRoleFields.map(({ name, snapshot: field, label, multiple }) => <Form.Item key={name} name={canEditPeople ? name : undefined} label={label} extra={peopleInherited ? <Typography.Text type="secondary">子项目人员资料继承自主项目</Typography.Text> : editable && !(multiple ? rolePeople(snapshot, field).length : snapshot[name]) && snapshot[field] ? `历史记录：${String(snapshot[field])}（尚未关联人员，请重新选择）` : undefined}>
      {canEditPeople ? multiple ? <RemoteMultiSelect loadOptions={loadPeople} initialPeople={rolePeople(snapshot, field)} disabled={pending} /> : <RemoteSelect kind="people" loadOptions={loadPeople} initialLabel={snapshot[name] ? `${String(snapshot[field] ?? "姓名未维护")} · ${String(snapshot[`${field}_employee_no`] ?? "")}` : undefined} disabled={pending} /> : <Input readOnly disabled value={multiple ? roleDisplay(snapshot, field) : String(snapshot[field] ?? "—")} />}
    </Form.Item>)}
    <Form.Item name="project_tag" label="项目标记"><Input maxLength={tagMaxLength} placeholder="选填，例如：重点客户、加急交付、多语种" /></Form.Item>
  </>;
}
