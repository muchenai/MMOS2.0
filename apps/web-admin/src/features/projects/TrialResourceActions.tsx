import { Alert, Button, Modal, Popconfirm, Space, Table } from "antd";
import { useCallback, useRef, useState } from "react";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { api, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";

type Kind = "recommendation" | "secondment";
type Candidate = Schema["TrialResourceOption"];
type Pool = Schema["RecommendationRequestInput"]["pool"];

export function TrialResourceActions({ trial }: { trial: Schema["TrialOut"] }) {
  const [kind, setKind] = useState<Kind>();
  const recommend = trial.can_request_recommendation;
  const borrow = trial.can_request_secondment;
  if (!recommend && !borrow) return null;
  return <Space wrap>
    {recommend && <Button onClick={() => setKind("recommendation")}>人员推荐</Button>}
    {borrow && <Button onClick={() => setKind("secondment")}>申请借调</Button>}
    {kind && (kind === "recommendation" ? recommend : borrow) &&
      <ResourceDialog key={kind} trialId={trial.trial_id} kind={kind} close={() => setKind(undefined)} />}
  </Space>;
}

function ResourceDialog({ trialId, kind, close }: { trialId: number; kind: Kind; close: () => void }) {
  const state = useResource(useCallback((signal: AbortSignal) =>
    api.trialResources(trialId, kind, signal), [trialId, kind]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(state.deny);
  const keys = useRef(new Map<string, string>());
  const recommend = kind === "recommendation";
  const data = state.data;

  function submit(choice: Pool | Candidate) {
    const option = typeof choice === "string" ? choice : candidateKey(choice);
    const key = keys.current.get(option) ?? createIdempotencyKey();
    keys.current.set(option, key);
    return mutation.run(async () => {
      if (typeof choice === "string") {
        await api.recommendTrialPeople(trialId, { pool: choice, idempotency_key: key });
      } else {
        await api.requestTrialSecondment(trialId, {
          candidate_id: choice.candidate_id,
          recruitment_person_id: choice.recruitment_person_id,
          idempotency_key: key,
        });
      }
    }, () => {
      keys.current.delete(option);
      state.reload();
    });
  }

  const canQuery = data?.configured && !data.recommendation_pending && !mutation.pending;
  return <Modal open width={660} title={recommend ? "人员推荐" : "申请借调"} footer={null}
    onCancel={close} closable={!mutation.pending} keyboard={!mutation.pending} mask={{ closable: !mutation.pending }}>
    {!data ? <ResourceState error={state.error} reload={state.reload} /> :
      <Space orientation="vertical" style={{ width: "100%" }} size="middle">
        {!data.configured && <Alert type="warning" showIcon title={recommend ? "人员推荐服务未配置" : "借调服务未配置"} />}
        {mutation.error && <Alert type="error" title={mutation.error.message} />}
        <Space wrap>
          {recommend && <Button type="primary" disabled={!canQuery} onClick={() => void submit("IDLE")}>查询空闲人员</Button>}
          {recommend && data.can_query_other &&
            <Button disabled={!canQuery} onClick={() => void submit("OTHER_PROJECT")}>查询其他项目</Button>}
          <Button disabled={mutation.pending} onClick={() => { mutation.reset(); state.reload(); }}>刷新</Button>
        </Space>
        <Table<Candidate> rowKey={candidateKey} size="small" dataSource={data.candidates}
          locale={{ emptyText: recommend ? "暂无有效人选" : "暂无可借调人员" }}
          pagination={{ pageSize: 5, hideOnSinglePage: true, showSizeChanger: false }}
          columns={[
            { title: "人员", dataIndex: "display_name" },
            { title: "来源", dataIndex: "source" },
            ...(!recommend ? [{
              title: "操作", width: 90, render: (_: unknown, row: Candidate) => (
                <Popconfirm title={`确认借调${row.display_name}？`} okText="确认借调" cancelText="取消"
                  disabled={mutation.pending || !data.configured} onConfirm={() => submit(row)}>
                  <Button size="small" disabled={mutation.pending || !data.configured}>借调</Button>
                </Popconfirm>
              ),
            }] : []),
          ]} />
        <Table size="small" rowKey="request_id" dataSource={data.records} locale={{ emptyText: "暂无申请" }}
          pagination={{ pageSize: 5, hideOnSinglePage: true, showSizeChanger: false }}
          columns={[
            { title: "申请时间", dataIndex: "created_at", render: formatDateTime },
            { title: recommend ? "推荐范围" : "借调人员", dataIndex: "subject" },
            { title: "申请状态", dataIndex: "status_label" },
          ]} />
      </Space>}
  </Modal>;
}

function candidateKey(row: Candidate) {
  return row.candidate_id === null ? `recruitment-${row.recruitment_person_id}` : `candidate-${row.candidate_id}`;
}
