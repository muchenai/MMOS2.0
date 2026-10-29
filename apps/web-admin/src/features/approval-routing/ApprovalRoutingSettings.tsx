import { useState } from "react";
import { Alert, Collapse, Segmented, Table, Tag } from "antd";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { routingApi } from "./api";
import { RoutingEditor } from "./RoutingEditor";
import { CandidateTable } from "./CandidateTable";
import "./approval-routing-settings.css";

export function ApprovalRoutingSettings() {
  const state = useResource(routingApi.policies, { refreshOnPermissionsChanged: true });
  const [selected, setSelected] = useState("ORDINARY");
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const policy = state.data.items.find(row => row.project_type === selected);

  return (
    <section className="settings-panel routing-settings" aria-label="审批配置">
      <header className="routing-settings-heading">
        <h2>审批配置</h2>
        <p className="group-note">设置立项申请的审批人员，预览确认后发布。</p>
      </header>
      <div className="routing-settings-toolbar">
        <Segmented
          aria-label="项目类型"
          value={selected}
          onChange={setSelected}
          options={[{ value: "ORDINARY", label: "普通项目" }, { value: "SUBPROJECT", label: "子项目" }]}
        />
        {policy && <div className="routing-policy-status" aria-label="已发布配置状态">
          <Tag color={policy.configured && policy.enabled ? "success" : "default"}>{policy.configured ? policy.enabled ? "已发布 · 已启用" : "已发布 · 已停用" : "未配置 · 沿用旧规则"}</Tag>
          <span className="group-note">配置版本 {policy.version}</span>
        </div>}
      </div>
      {selected === "SUBPROJECT" && <Alert className="routing-legacy-notice" type="info" showIcon title="旧子项目立项配置仅供历史待办使用" description="新子项目的立项及初始报价统一使用“报价审批”中的复合策略，请在那里配置新提交的审批人员。" />}
      {policy && (
        <>
          <RoutingEditor
            layout="settings"
            key={`${selected}:${policy.version}`}
            initial={{
              version: policy.version,
              enabled: policy.enabled,
              person_ids: policy.person_ids,
              departments: policy.departments,
              reason: "",
            }}
            candidates={policy.candidates}
            selectedDepartmentLabels={policy.department_labels}
            previewRequest={body => routingApi.preview(policy.project_type, body)}
            saveRequest={(body, preview_token) => routingApi.save(policy.project_type, { ...body, preview_token })}
            onSaved={state.reload}
            onDenied={state.deny}
          />
          <Collapse key={selected} className="routing-reference" items={[
            { key: "candidates", label: `已发布冻结候选（${policy.candidates.length}）`, children: <CandidateTable candidates={policy.candidates} /> },
            { key: "history", label: `配置历史（${policy.history.length}）`, children: <Table
            rowKey="version"
            size="small"
            dataSource={policy.history}
            pagination={false}
            scroll={{ x: 500 }}
            columns={[
              { title: "版本", dataIndex: "version" },
              { title: "时间", dataIndex: "created_at", render: formatDateTime },
              { title: "操作人 ID", dataIndex: "actor_id" },
              { title: "状态", render: (_, row) => row.enabled ? "启用" : "停用" },
              { title: "原因", dataIndex: "reason" },
            ]}
          /> },
          ]} />
        </>
      )}
    </section>
  );
}
