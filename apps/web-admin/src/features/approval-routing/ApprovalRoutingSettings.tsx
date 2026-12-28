import { Collapse, Segmented, Table, Tag } from "antd";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { usePersistedState } from "../../shared/navigation/usePersistedState";
import { routingApi } from "./api";
import { RoutingEditor } from "./RoutingEditor";
import { CandidateTable } from "./CandidateTable";
import "./approval-routing-settings.css";

export function ApprovalRoutingSettings() {
  const state = useResource(routingApi.policies, { refreshOnPermissionsChanged: true });
  const [selected, setSelected] = usePersistedState<"ORDINARY" | "SUBPROJECT">(
    "settings.approvalRouting.kind",
    "ORDINARY",
    { normalize: (raw) => (raw === "SUBPROJECT" ? "SUBPROJECT" : "ORDINARY") },
  );
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const policy = state.data.items.find(row => row.project_type === selected);

  return (
    <section className="settings-panel routing-settings" aria-label="审批配置">
      <header className="settings-panel-header routing-settings-heading">
        <div>
          <h2>审批配置</h2>
          <p className="group-note">设置立项申请的审批人员，核对名单后保存生效。需审批的子项目使用“子项目”配置。</p>
        </div>
      </header>
      <div className="settings-panel-toolbar routing-settings-toolbar">
        <Segmented<"ORDINARY" | "SUBPROJECT">
          aria-label="项目类型"
          value={selected}
          onChange={setSelected}
          options={[{ value: "ORDINARY", label: "主项目" }, { value: "SUBPROJECT", label: "子项目" }]}
        />
        {policy && <div className="routing-policy-status" aria-label="已发布配置状态">
          <Tag color={policy.configured && policy.enabled ? "success" : "default"}>{policy.configured ? policy.enabled ? "已发布 · 已启用" : "已发布 · 已停用" : "未配置 · 沿用默认规则"}</Tag>
        </div>}
      </div>

      {policy && (
        <div className="routing-settings-workspace">
          <div className="routing-settings-main">
            <RoutingEditor
              layout="settings"
              key={`${selected}:${policy.version}`}
              initial={{
                version: policy.version,
                enabled: policy.configured ? policy.enabled : true,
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
          </div>
          <aside className="routing-settings-aside" aria-label="已生效名单参考">
            <div className="routing-aside-header">
              <h3>当前生效名单</h3>
              <p className="group-note">点击下方条目按需展开查看当前可审批人员与历史修改记录。</p>
            </div>
            <div className="routing-aside-metrics">
              <div className="routing-aside-metric">
                <span>当前审批人</span>
                <strong>{policy.candidates.length}</strong>
              </div>
              <div className="routing-aside-metric">
                <span>修改记录</span>
                <strong>{policy.history.length}</strong>
              </div>
            </div>
            <Collapse key={selected} className="routing-reference" items={[
              { key: "candidates", label: `当前可审批人员（${policy.candidates.length}）`, children: <CandidateTable candidates={policy.candidates} /> },
              { key: "history", label: `修改记录（${policy.history.length}）`, children: <Table
                rowKey="version"
                size="small"
                dataSource={policy.history}
                pagination={false}
                scroll={{ x: 460 }}
                columns={[
                  { title: "时间", dataIndex: "created_at", render: formatDateTime },
                  { title: "修改人", key: "actor", render: (_, row) => row.actor_name?.trim() || "系统记录" },
                  { title: "状态", render: (_, row) => row.enabled ? "启用" : "停用" },
                  { title: "原因", dataIndex: "reason" },
                ]}
              /> },
            ]} />
          </aside>
        </div>
      )}
    </section>
  );
}
