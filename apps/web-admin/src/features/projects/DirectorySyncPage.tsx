import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Descriptions, Form, Input, Modal, Select, Space, Table, Tabs } from "antd";
import { EntityListPage } from "@mmos/ui";
import { api, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { CodeValue, DateTimeValue } from "../../shared/presentation/DataValue";

type Batch = Schema["DirectoryBatchOut"];
type Review = { kind: "department"; row: Schema["DepartmentPreview"] } | { kind: "item"; row: Schema["UserPreview"] };

function reviewValues(review: Review) {
  if (review.kind === "department") return {
    action: review.row.decision === "REVIEW" ? undefined : review.row.decision,
    organization_id: review.row.organization_id ?? undefined,
  };
  return {
    action: review.row.decision === "REVIEW" ? undefined : review.row.decision,
    department_id: review.row.chosen_department_id ?? undefined,
    position_id: review.row.chosen_position_id ?? undefined,
    position_name: review.row.chosen_position_name ?? "",
  };
}

export function DirectorySyncPage({ navigate }: { navigate: (path: string) => void }) {
  const list = useResource(useCallback((signal: AbortSignal) => api.directoryBatches(signal), []));
  const [selectedId, setSelectedId] = useState<number>();
  const [review, setReview] = useState<Review>();
  const [form] = Form.useForm();
  useEffect(() => {
    if (review) {
      form.resetFields();
      form.setFieldsValue(reviewValues(review));
    }
  }, [form, review]);
  const reviewDepartmentId = Form.useWatch("department_id", form);
  const [peoplePage, setPeoplePage] = useState(1);
  const [peoplePageSize, setPeoplePageSize] = useState(20);
  const [activePreviewTab, setActivePreviewTab] = useState("departments");
  const detail = useResource(useCallback(async (signal: AbortSignal) => selectedId ? api.directoryBatch(selectedId, signal) : null, [selectedId]));
  const departments = useResource(useCallback((signal: AbortSignal) => api.departments(signal), []));
  const positions = useResource(useCallback((signal: AbortSignal) => api.positions(signal), []));
  const mutation = useMutation();
  const batch = detail.data;
  const editable = batch?.mode === "INITIAL" && batch.status === "PREVIEW";
  const mappedDepartmentId = batch?.departments.find((item) => item.external_id === reviewDepartmentId)?.organization_id;
  const refresh = () => { list.reload(); detail.reload(); };
  const run = (work: () => Promise<Batch>) => void mutation.run(work, (updated) => { setSelectedId(updated.id); setReview(undefined); refresh(); });
  return <EntityListPage title="飞书通讯录导入" actions={<Space><Button type="primary" loading={mutation.pending} onClick={() => run(api.requestDirectoryBatch)}>发起导入</Button></Space>}>
    <Alert type="info" title="读取飞书后可按同租户唯一工号，为人员主库中启用的员工自动建立飞书登录关联。部门与任职差异仍需人工核对。" style={{ marginBottom: 16 }} />
    {mutation.error && !selectedId && <Alert type="error" title={mutation.error.message} style={{ marginBottom: 16 }} />}
    {!list.data ? <ResourceState error={list.error} reload={list.reload} /> : <Table onRow={(row) => clickableRow(() => { setPeoplePage(1); setActivePreviewTab("departments"); setSelectedId(row.id); })} rowKey="id" dataSource={list.data} pagination={false} columns={[
      { title: "批次", dataIndex: "id", render: (value: number) => <CodeValue value={value} /> }, { title: "创建时间", dataIndex: "created_at", render: (value: string) => <DateTimeValue value={value} /> },
      { title: "类型", dataIndex: "mode", render: (value: string) => <EnumTag domain="directoryMode" value={value} /> },
      { title: "状态", dataIndex: "status", render: (value: string) => <EnumTag domain="directoryBatch" value={value} /> },
      { title: "操作", render: (_, row: Batch) => <Button onClick={() => { setPeoplePage(1); setActivePreviewTab("departments"); setSelectedId(row.id); }}>查看预览</Button> },
    ]} />}
    {selectedId && <Modal open title={`导入批次 #${selectedId}`} width={980} footer={null} onCancel={() => setSelectedId(undefined)} destroyOnHidden>
      {mutation.error && !review && <Alert type="error" title={mutation.error.message} style={{ marginBottom: 16 }} />}
      {!batch ? <ResourceState error={detail.error} reload={detail.reload} /> : <>
        <Descriptions size="small" column={2} items={[{ key: "status", label: "状态", children: <EnumTag domain="directoryBatch" value={batch.status} /> }, { key: "mode", label: "类型", children: <EnumTag domain="directoryMode" value={batch.mode} /> }, { key: "scope", label: "读取范围", children: <pre>{JSON.stringify(batch.scope, null, 2)}</pre> }, { key: "summary", label: "汇总", children: <pre>{JSON.stringify(batch.summary, null, 2)}</pre> }, ...(batch.error_code ? [{ key: "error", label: "错误码", children: batch.error_code }] : [])]} />
        {batch.account_sync && <Alert type="success" title={`账号同步完成：新增人员 ${batch.account_sync.people_imported ?? 0} 人，可登录 ${batch.account_sync.ready ?? 0} 人，新建账号 ${batch.account_sync.accounts_created ?? 0} 个，关联人员 ${batch.account_sync.people_linked ?? 0} 人；待核查 ${batch.account_sync.review_required ?? 0} 人、待配置任职 ${batch.account_sync.assignment_pending ?? 0} 人、绑定冲突 ${batch.account_sync.conflict ?? 0} 人。`} style={{ marginBottom: 16 }} />}
        {batch.mode === "DIFF" && <Alert type="warning" title="差异仅供查看。请到人员主库人工更新任职资料。" action={<Button onClick={() => navigate("/people")}>前往人员主库</Button>} />}
        <Tabs activeKey={activePreviewTab} onChange={setActivePreviewTab} items={[
          { key: "departments", label: `部门预览 (${batch.departments.length})`, children: <Table rowKey="external_id" dataSource={batch.departments} pagination={false} scroll={{ x: 750 }} columns={[{ title: "外部编号", dataIndex: "external_id" }, { title: "名称", dataIndex: "name" }, { title: "上级编号", dataIndex: "parent_external_id" }, { title: "分类", dataIndex: "classification", render: (value: string) => <EnumTag domain="directoryClassification" value={value} /> }, { title: "处理", dataIndex: "decision", render: (value: string) => <EnumTag domain="directoryDecision" value={value} /> }, { title: "操作", render: (_, row: Schema["DepartmentPreview"]) => editable && row.decision !== "KEEP" ? <Button onClick={() => setReview({ kind: "department", row })}>处理</Button> : batch.mode === "DIFF" && row.classification !== "MAPPED" ? <Button onClick={() => navigate(row.organization_id ? `/organization?department=${row.organization_id}` : "/organization")}>维护部门</Button> : null }]} /> },
          { key: "people", label: `人员预览 (${batch.items.length})`, children: <Table rowKey="open_id" dataSource={batch.items} pagination={{ current: Math.min(peoplePage, Math.max(1, Math.ceil(batch.items.length / peoplePageSize))), pageSize: peoplePageSize, showSizeChanger: true, pageSizeOptions: [20, 50], onChange: (page, size) => { setPeoplePage(page); setPeoplePageSize(size); } }} scroll={{ x: 1050 }} columns={[{ title: "员工编号", dataIndex: "employee_no" }, { title: "姓名", dataIndex: "name" }, { title: "职位", dataIndex: "job_title" }, { title: "部门编号", dataIndex: "department_ids", render: (ids: string[]) => ids.join("、") }, { title: "分类", dataIndex: "classification", render: (value: string) => <EnumTag domain="directoryClassification" value={value} /> }, { title: "处理", dataIndex: "decision", render: (value: string) => <EnumTag domain="directoryDecision" value={value} /> }, { title: "操作", render: (_, row: Schema["UserPreview"]) => editable && row.decision !== "KEEP" ? <Button onClick={() => setReview({ kind: "item", row })}>处理</Button> : batch.mode === "DIFF" && row.classification !== "MATCH" ? <Button onClick={() => navigate(row.employee_no ? `/people?search=${encodeURIComponent(row.employee_no)}` : "/people")}>维护人员</Button> : null }]} /> },
        ]} />
        {(batch.status === "PREVIEW" || batch.status === "CONFIRMED") && <Space style={{ marginTop: 16 }}>{batch.mode === "DIFF" && batch.status === "PREVIEW" && <Button type="primary" disabled={!!batch.account_sync || batch.id !== list.data?.[0]?.id} loading={mutation.pending} onClick={() => run(() => api.confirmDirectoryAccounts(batch.id))}>同步飞书账号</Button>}{editable && <Button disabled={batch.departments.some((row) => row.decision === "REVIEW") || batch.items.some((row) => row.decision === "REVIEW")} loading={mutation.pending} onClick={() => run(() => api.confirmDirectoryBatch(batch.id))}>确认首次导入</Button>}</Space>}
      </>}
    </Modal>}
    {review && batch && <Modal open title={review.kind === "department" ? `处理部门：${review.row.name}` : `处理人员：${review.row.name}`} footer={null} onCancel={() => setReview(undefined)} destroyOnHidden>
      {mutation.error && <Alert type="error" title={mutation.error.message} style={{ marginBottom: 16 }} />}
      <Form form={form} layout="vertical" preserve={false} onFinish={(values) => {
        if (review.kind === "department") run(() => api.resolveDirectoryDepartment(batch.id, review.row.external_id, values as Schema["DepartmentResolution"]));
        else run(() => api.resolveDirectoryItem(batch.id, review.row.open_id, values as Schema["ItemResolution"]));
      }}>
        <Form.Item name="action" label="处理方式" rules={[{ required: true }]}><Select options={review.kind === "department" ? [{ value: "CREATE", label: "创建部门" }, { value: "USE", label: "映射到已有部门" }] : [{ value: "IMPORT", label: "导入" }, { value: "SKIP", label: "跳过" }]} /></Form.Item>
        {review.kind === "department" ? <Form.Item noStyle shouldUpdate={(previous, current) => previous.action !== current.action}>{({ getFieldValue }) => getFieldValue("action") === "USE" && <Form.Item name="organization_id" label="已有部门" rules={[{ required: true }]}><Select options={(departments.data ?? []).filter((item) => item.status === "ACTIVE").map((item) => ({ value: item.organization_id, label: item.organization_name }))} /></Form.Item>}</Form.Item> :
          <Form.Item noStyle shouldUpdate={(previous, current) => previous.action !== current.action}>{({ getFieldValue }) => getFieldValue("action") === "IMPORT" && <>
            <Form.Item name="department_id" label="导入部门" rules={[{ required: true }]}><Select onChange={() => form.setFieldValue("position_id", undefined)} options={batch.departments.map((item) => ({ value: item.external_id, label: item.name }))} /></Form.Item>
            <Form.Item name="position_id" label="已有职位"><Select allowClear disabled={!mappedDepartmentId} options={(positions.data ?? []).filter((item) => item.status === "ACTIVE" && item.organization_id === mappedDepartmentId).map((item) => ({ value: item.position_id, label: item.position_name }))} /></Form.Item>
            <Form.Item name="position_name" label="新职位名称"><Input maxLength={128} placeholder="无已有职位时填写" /></Form.Item>
          </>}</Form.Item>}
        <Space><Button type="primary" htmlType="submit" loading={mutation.pending}>保存处理</Button><Button onClick={() => setReview(undefined)}>取消</Button></Space>
      </Form>
    </Modal>}
  </EntityListPage>;
}
import { clickableRow } from "@mmos/ui";
