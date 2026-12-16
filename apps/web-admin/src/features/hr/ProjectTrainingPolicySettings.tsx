import { useCallback, useState } from "react";
import { Alert, Button, Input, Space, Table, Tag, Typography } from "antd";
import type { components } from "@mmos/api-client";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { usePersistedState } from "../../shared/navigation/usePersistedState";
import { ApiError } from "../projects/api";
import { ResourceState } from "../projects/ResourceState";
import { useResource } from "../projects/useResource";
import { parseTrainingDays, projectTrainingApi, TRAINING_DAYS_ERROR } from "./projectTrainingApi";

type PolicyItem = components["schemas"]["TrainingPolicyItem"];

export function ProjectTrainingPolicySettings() {
  const [search, setSearch, resetSearch] = usePersistedState<string>(
    "settings.trainingPolicies.search",
    "",
    { normalize: (raw, fallback) => (typeof raw === "string" ? raw : fallback) },
  );
  const [drafts, setDrafts] = useState<Record<number, string>>({});
  const [rowErrors, setRowErrors] = useState<Record<number, string>>({});
  const [savingId, setSavingId] = useState<number>();
  const [error, setError] = useState<Error>();
  const [notice, setNotice] = useState("");

  const load = useCallback(
    (signal: AbortSignal) => projectTrainingApi.policies(search, signal),
    [search],
  );
  const state = useResource(load, {
    refreshOnPermissionsChanged: true,
    preserveDataOnReload: true,
  });

  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;

  async function saveRow(item: PolicyItem) {
    if (savingId !== undefined) return;
    const raw = drafts[item.project_id] ?? String(item.days);
    const parsed = parseTrainingDays(raw);
    if (parsed === null) {
      setRowErrors((prev) => ({ ...prev, [item.project_id]: TRAINING_DAYS_ERROR }));
      setError(new Error(`「${item.project_name}」${TRAINING_DAYS_ERROR}`));
      return;
    }
    setSavingId(item.project_id);
    setRowErrors((prev) => {
      if (!(item.project_id in prev)) return prev;
      const next = { ...prev };
      delete next[item.project_id];
      return next;
    });
    setError(undefined);
    setNotice("");
    try {
      await projectTrainingApi.savePolicy(item.project_id, {
        days: parsed,
        expected_version: item.version,
      });
      setDrafts((prev) => {
        const next = { ...prev };
        delete next[item.project_id];
        return next;
      });
      setNotice(`已将「${item.project_name}」的培训周期更新为 ${parsed} 个工作日。`);
      state.reload();
    } catch (cause) {
      const failure = cause instanceof Error ? cause : new Error("保存失败，请重试");
      if (failure instanceof ApiError && [401, 403, 404].includes(failure.status)) {
        state.deny(failure);
      } else {
        setError(failure);
      }
    } finally {
      setSavingId(undefined);
    }
  }

  return (
    <section className="settings-panel" aria-label="项目培训周期">
      <header className="settings-panel-header">
        <div>
          <h2>项目培训周期</h2>
          <p className="group-note">
            为各进行中项目配置岗前培训工作日天数（未配置时默认 3 天）。保存后，候选人库中归属于该项目的待签退候选人会同步展示对应天数，并在新人首次签退时锁定为本次培训周期。
          </p>
        </div>
      </header>

      <div className="settings-panel-toolbar">
        <Space wrap>
          <ControlledSearchInput
            placeholder="按项目名称或项目编码搜索"
            value={search}
            submitOnEmptyChange
            onSearch={setSearch}
            style={{ width: 280 }}
          />
          {search && <Button onClick={resetSearch}>清除条件</Button>}
          <Button onClick={state.reload} loading={state.loading}>
            刷新
          </Button>
        </Space>
        <Typography.Text type="secondary" style={{ fontSize: 13 }}>
          共 {state.data.items.length} 个进行中项目
        </Typography.Text>
      </div>

      <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
        {notice && <Alert type="success" showIcon title={notice} />}
        {error && (
          <Alert
            type="error"
            showIcon
            title={error.message}
            action={
              error instanceof ApiError && error.status === 409 ? (
                <Button
                  size="small"
                  onClick={() => {
                    setError(undefined);
                    state.reload();
                  }}
                >
                  重新加载
                </Button>
              ) : undefined
            }
          />
        )}

        <Table<PolicyItem>
          rowKey="project_id"
          size="small"
          loading={state.loading}
          scroll={{ x: 960 }}
          dataSource={state.data.items}
          pagination={{ pageSize: 20, showSizeChanger: true }}
          columns={[
            { title: "项目编码", dataIndex: "project_code", width: 180 },
            {
              title: "项目名称",
              dataIndex: "project_name",
              render: (name: string) => <Typography.Text strong>{name}</Typography.Text>,
            },
            {
              title: "当前配置",
              key: "current",
              width: 150,
              render: (_, item) => (
                <Space size={6}>
                  <Tag color={item.version > 0 ? "blue" : "default"}>
                    {item.days} 个工作日
                  </Tag>
                  {item.version === 0 && (
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      默认
                    </Typography.Text>
                  )}
                </Space>
              ),
            },
            {
              title: "设置培训天数",
              key: "days",
              width: 220,
              render: (_, item) => {
                const rowError = rowErrors[item.project_id];
                return (
                  <div>
                    <Space size={6} align="center">
                      <Input
                        inputMode="numeric"
                        status={rowError ? "error" : undefined}
                        aria-label={`${item.project_name}培训工作日天数`}
                        aria-invalid={Boolean(rowError)}
                        value={drafts[item.project_id] ?? String(item.days)}
                        disabled={savingId !== undefined}
                        onChange={(event) => {
                          const value = event.target.value;
                          setDrafts((prev) => ({
                            ...prev,
                            [item.project_id]: value,
                          }));
                          if (rowError) {
                            setRowErrors((prev) => {
                              const next = { ...prev };
                              delete next[item.project_id];
                              return next;
                            });
                          }
                        }}
                        style={{ width: 96 }}
                      />
                      <Typography.Text type="secondary">天</Typography.Text>
                    </Space>
                    {rowError && (
                      <Typography.Text
                        type="danger"
                        style={{ display: "block", fontSize: 12, marginTop: 4 }}
                      >
                        {rowError}
                      </Typography.Text>
                    )}
                  </div>
                );
              },
            },
            {
              title: "最近更新时间",
              dataIndex: "updated_at",
              width: 180,
              render: (value: string | null | undefined) =>
                value ? formatDateTime(value) : "默认（未单独配置）",
            },
            {
              title: "操作",
              key: "actions",
              width: 100,
              render: (_, item) => {
                const draft = drafts[item.project_id];
                const changed = draft !== undefined && draft.trim() !== String(item.days);
                return (
                  <Button
                    type={changed ? "primary" : "default"}
                    size="small"
                    aria-label={`保存 ${item.project_name} 培训周期`}
                    loading={savingId === item.project_id}
                    disabled={savingId !== undefined && savingId !== item.project_id}
                    onClick={() => void saveRow(item)}
                  >
                    保存
                  </Button>
                );
              },
            },
          ]}
        />
      </Space>
    </section>
  );
}
