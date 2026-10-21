import { useState } from "react";
import { Table, Tabs } from "antd";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { routingApi } from "./api";
import { RoutingEditor } from "./RoutingEditor";
import { CandidateTable } from "./CandidateTable";

export function ApprovalRoutingSettings() {
  const state = useResource(routingApi.policies, { refreshOnPermissionsChanged: true });
  const [selected, setSelected] = useState("ORDINARY");
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const policy = state.data.items.find(row => row.project_type === selected);

  return (
    <section aria-label="审批配置">
      <h2>审批配置</h2>
      <Tabs
        activeKey={selected}
        onChange={setSelected}
        items={[{ key: "ORDINARY", label: "普通项目" }, { key: "SUBPROJECT", label: "子项目" }]}
      />
      {policy && (
        <>
          <p>
            {policy.configured ? policy.enabled ? "已发布 · 已启用" : "已发布 · 已停用" : "未配置 · 沿用旧规则"}
            {" · "}配置版本 {policy.version}
          </p>
          <RoutingEditor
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
          <h3>已发布冻结候选</h3>
          <CandidateTable candidates={policy.candidates} />
          <h3>配置历史</h3>
          <Table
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
          />
        </>
      )}
    </section>
  );
}
