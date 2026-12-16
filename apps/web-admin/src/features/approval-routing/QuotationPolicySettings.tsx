import { useState } from "react";
import { Alert, Collapse, Select, Table, Tag } from "antd";
import type { Schema } from "../projects/api";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { usePersistedState } from "../../shared/navigation/usePersistedState";
import { routingApi } from "./api";
import { RoutingEditor } from "./RoutingEditor";
import { CandidateTable } from "./CandidateTable";
import { quotationPolicyKinds, quotationPolicyModes } from "./policyLabels";
import "./approval-routing-settings.css";

export function QuotationPolicySettings() {
  const state = useResource(routingApi.quotationPolicies, { refreshOnPermissionsChanged: true });
  const [selected, setSelected] = usePersistedState<Schema["QuotationPolicyOut"]["kind"]>(
    "settings.quotationPolicy.kind",
    "ORDINARY_QUOTATION",
    {
      normalize: (raw) =>
        typeof raw === "string" && raw in quotationPolicyKinds
          ? (raw as Schema["QuotationPolicyOut"]["kind"])
          : "ORDINARY_QUOTATION",
    },
  );
  const [published, setPublished] = useState(false);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const policy = state.data.items.find(row => row.kind === selected);
  return <section className="settings-panel routing-settings" aria-label="报价审批策略">
    <header className="settings-panel-header routing-settings-heading">
      <div>
        <h2>报价审批策略</h2>
        <p className="group-note">这三项策略仅适用于修订 7 以前的项目流程。发布后仅影响这些流程的新提交，已生成的待办、已生效报价及历史票款不变。</p>
      </div>
    </header>
    {published && <Alert className="routing-published-alert" type="success" showIcon title="报价审批策略已发布" />}
    <div className="settings-panel-toolbar routing-settings-toolbar">
      <div className="routing-toolbar-selector">
        <span className="routing-toolbar-label">报价业务类型</span>
        <Select
          aria-label="报价业务类型"
          className="routing-kind-select"
          value={selected}
          onChange={kind => { setSelected(kind); setPublished(false); }}
          options={Object.entries(quotationPolicyKinds).map(([value, label]) => ({ value, label }))}
        />
      </div>
      {policy && <div className="routing-policy-status" aria-label="已发布配置状态">
        <Tag color={policy.configured ? "success" : "default"}>{policy.configured ? `已发布 · ${quotationPolicyModes[policy.mode]}` : "系统默认规则 · 按免审权限处理"}</Tag>
      </div>}
    </div>
    {policy && <div className="routing-settings-workspace">
      <div className="routing-settings-main">
        <RoutingEditor
          layout="settings"
          key={`${selected}:${policy.version}`}
          initial={{ version: policy.version, mode: policy.mode, person_ids: policy.person_ids, departments: policy.departments, reason: "" }}
          candidates={policy.candidates}
          selectedDepartmentLabels={policy.department_labels}
          previewRequest={body => routingApi.previewQuotationPolicy(policy.kind, body)}
          saveRequest={(body, preview_token) => routingApi.saveQuotationPolicy(policy.kind, { ...body, preview_token })}
          onSaved={() => { setPublished(true); state.reload(); }}
          onReload={state.reload}
          onDraftChange={() => setPublished(false)}
          onDenied={state.deny}
        />
      </div>
      <aside className="routing-settings-aside" aria-label="已发布策略参考">
        <div className="routing-aside-header">
          <h3>当前生效参考</h3>
          <p className="group-note">点击下方条目按需展开查看当前冻结候选人及历史策略记录。</p>
        </div>
        <div className="routing-aside-metrics">
          <div className="routing-aside-metric">
            <span>冻结候选</span>
            <strong>{policy.candidates.length}</strong>
          </div>
          <div className="routing-aside-metric">
            <span>调整记录</span>
            <strong>{policy.history.length}</strong>
          </div>
        </div>
        <Collapse className="routing-reference" key={selected} items={[
          { key: "candidates", label: `已发布冻结候选（${policy.candidates.length}）`, children: <CandidateTable candidates={policy.candidates} /> },
          { key: "history", label: `配置历史（${policy.history.length}）`, children: <Table size="small" rowKey="version" dataSource={policy.history} pagination={false} scroll={{ x: 480 }} columns={[{ title: "时间", dataIndex: "created_at", render: formatDateTime }, { title: "操作人 ID", dataIndex: "actor_id" }, { title: "审批模式", dataIndex: "mode", render: (mode: Schema["QuotationPolicyOut"]["mode"]) => quotationPolicyModes[mode] }, { title: "原因", dataIndex: "reason" }]} /> },
        ]} />
      </aside>
    </div>}
  </section>;
}
