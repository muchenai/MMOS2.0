import { Alert, Button, Descriptions, Form, Input, Space } from "antd";
import { useCallback, useState } from "react";
import { ApplicationBusinessFields } from "./ApplicationBusinessFields";
import { ApplicationChanges, ApplicationSource, ProjectPlanFields, ProjectTypeFields, SourcePicker } from "./UnifiedApplication";
import { api, type OptionKind, type Query, type Schema } from "./api";
import { PmoPmSelect } from "./PmoPmSelect";
import { applicationBusinessValues } from "./applicationFieldDefinitions";
import { useResource } from "./useResource";
import { RequirementAttachments } from "./RequirementAttachments";
import { checkRequirementUploads } from "./requirementUploadRules";

type RecordValues = Record<string, unknown>;

export function InitiationReview({ application, pending, changes, onChanges }: {
  application: Schema["ApprovalApplicationOut"];
  pending: boolean;
  changes: RecordValues;
  onChanges: (values: RecordValues) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [form] = Form.useForm<RecordValues>();
  const snapshot = application.snapshot;
  const fields = application.review_editable_fields ?? [];
  const initial: RecordValues = {
    ...snapshot, ...applicationBusinessValues(snapshot), project_type: application.project_type,
    source_requirement_id: application.source_requirement_id, source_requirement_version:application.source_requirement_version,
    parent_id: application.parent_id, pm_id: application.responsible_pm_id,
  };
  const loadPeople = useCallback((_kind: OptionKind, query: Query, signal: AbortSignal) =>
    api.applicationPeople(application.id, query, signal), [application.id]);
  const reference = changes.source_requirement_id;
  const source = useResource(useCallback((signal: AbortSignal) => typeof reference === "number"
    ? api.requirement(reference, signal) : Promise.resolve(undefined), [reference]));
  const update = (values: RecordValues) => {
    const diff: RecordValues = {};
    for (const [key, value] of Object.entries(values)) {
      if (!fields.includes(key)) continue;
      if (key === "append_attachment_file_ids" && Array.isArray(value) && value.length === 0) continue;
      if (JSON.stringify(value ?? null) !== JSON.stringify(initial[key] ?? null))
        diff[key] = value ?? null;
    }
    if (values.project_type === "ORDINARY" && initial.parent_id) diff.parent_id = null;
    if (typeof values.unit_price === "string" && values.unit_price.trim())
      diff.quotation = { unit_price: values.unit_price, pricing_method: values.pricing_method, currency: "CNY" };
    if (diff.source_requirement_id != null && diff.source_requirement_id === source.data?.id)
      diff.source_requirement_version = source.data.version;
    onChanges(diff);
  };
  const cancel = () => {
    form.resetFields();
    onChanges({});
    setEditing(false);
  };
  return <>
    <ApplicationSource application={application} />
    <Descriptions size="small" bordered items={[
      {key:"trial",label:"是否跳过试标",children:snapshot.requires_trial ? "否" : "是"},
      {key:"timing",label:"是否延迟报价",children:snapshot.quotation_timing === "BEFORE_START" ? "否" : "是"},
      {key:"pm",label:"责任 PM",children:String(snapshot.pm_name ?? "—")},
    ]} />
    {fields.length > 0 && <Space>
      <Button disabled={pending} onClick={() => editing ? cancel() : setEditing(true)}>{editing ? "取消编辑" : "修改申请"}</Button>
    </Space>}
    {editing && <Form form={form} initialValues={initial} onValuesChange={(_, values) => update(values)} layout="vertical" disabled={pending}>
      <div className="subproject-fields-grid">
        <ProjectTypeFields fixed={!fields.includes("parent_id")} allowChildren={fields.includes("project_type")} parentName={String(snapshot.main_project_name ?? "")} />
        <Form.Item name="project_name" label="项目名称"><Input maxLength={200} /></Form.Item>
        {fields.includes("pm_id") && <Form.Item name="pm_id" label="责任 PM"><PmoPmSelect applicationId={application.id} initialLabel={String(snapshot.pm_name ?? "")} /></Form.Item>}
        {fields.includes("source_requirement_id") && <SourcePicker label={String(application.requirement_input?.name ?? "")} />}
        {source.error && <Alert type="error" title={source.error.message} />}
        {source.data && <Button disabled={changes.source_requirement_version === source.data.version}
          onClick={() => update(form.getFieldsValue())}>确认来源版本 {source.data.version}</Button>}
        <ApplicationBusinessFields applicationId={application.id} snapshot={snapshot} loadPeople={loadPeople} tagMaxLength={1000} />
        <ProjectPlanFields />
        {fields.includes("quotation") && <Form.Item name="unit_price" label="随单报价"><Input inputMode="decimal" suffix="元" /></Form.Item>}
      </div>
      {fields.includes("append_attachment_file_ids") &&
        <Form.Item name="append_attachment_file_ids" label="本轮审核补充件" rules={[{ validator: checkRequirementUploads }]}>
          <RequirementAttachments applicationId={application.id} initiation />
        </Form.Item>}
      {Object.keys(changes).length > 0 && <ApplicationChanges changes={changes} before={initial} restore={key => {
        if (key === "source_requirement_version") key = "source_requirement_id";
        form.resetFields([key === "quotation" ? "unit_price" : key]);
        update(form.getFieldsValue());
      }} />}
    </Form>}
  </>;
}
