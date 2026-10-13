import { useCallback, useRef, useState } from "react";
import { Alert, Input, Modal, Space, Table, Typography } from "antd";
import { ApiError, api, type Schema } from "./api";
import { ResourceState } from "./ResourceState";
import { useMutation, useResource } from "./useResource";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { CodeValue, DateTimeValue } from "../../shared/presentation/DataValue";

type Requirement = Schema["RequirementListItem"];

export function ApplicationRequirementPicker({ navigate, onClose }: {
  navigate: (path: string) => void;
  onClose: () => void;
}) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [selectedId, setSelectedId] = useState<number>();
  const keys = useRef(new Map<number, string>());
  const state = useResource(useCallback((signal: AbortSignal) =>
    api.availableRequirements({ search, offset: (page - 1) * 20, limit: 20 }, signal),
  [search, page]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(state.deny);
  const selected = state.data?.items.find(row => row.id === selectedId && row.can_claim);
  const next = () => {
    if (!selected || mutation.pending) return;
    // getRandomValues also works on the explicitly configured LAN HTTP environment.
    if (!keys.current.has(selected.id)) {
      const suffix = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, "0")).join("");
      keys.current.set(selected.id, `claim-${selected.id}-${suffix}`);
    }
    void mutation.run(async () => {
      try {
        return await api.claimRequirement(selected.id, selected.version, keys.current.get(selected.id)!);
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          setSelectedId(undefined);
          state.reload();
        }
        throw error;
      }
    }, application => navigate(`/applications/${application.id}`));
  };
  return <Modal open title="选择需求" width={960} onCancel={onClose} onOk={next}
    okText="下一步，填写申请" cancelText="取消" confirmLoading={mutation.pending}
    okButtonProps={{ disabled: !selected || state.loading, "aria-label": "下一步，填写申请" }} cancelButtonProps={{ disabled: mutation.pending }}
    closable={!mutation.pending} mask={{ closable: !mutation.pending }} keyboard={!mutation.pending}>
    <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
      <Typography.Paragraph type="secondary" style={{ margin: 0 }}>
        选择未承接、未下架的需求。下一步将生成申请草稿，需求进入承接中；补齐必填信息后才能提交审核或确认立项。
      </Typography.Paragraph>
      <Input.Search aria-label="搜索可申请需求" placeholder="搜索需求编号、名称或客户" allowClear disabled={mutation.pending}
        onSearch={value => { setSelectedId(undefined); setPage(1); setSearch(value.trim()); state.reload(); }} />
      {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
      {!state.data ? <ResourceState error={state.error} reload={() => { setSelectedId(undefined); state.reload(); }} /> :
        <Table<Requirement> rowKey="id" size="small" dataSource={state.data.items} scroll={{ x: 760 }}
          locale={{ emptyText: "暂无可申请需求" }}
          rowSelection={{ type: "radio", selectedRowKeys: selected ? [selected.id] : [],
            onChange: ids => setSelectedId(ids[0] as number),
            getCheckboxProps: row => ({ disabled: mutation.pending || !row.can_claim, "aria-label": `选择需求 ${row.name}` }),
          }}
          pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false,
            disabled: mutation.pending, onChange: value => { setSelectedId(undefined); setPage(value); state.reload(); } }}
          columns={[
            { title: "需求编号", dataIndex: "requirement_code", width: 170, render: (value: string | null) => <CodeValue value={value} /> },
            { title: "需求名称", dataIndex: "name", width: 230 },
            { title: "客户", dataIndex: "customer_name", width: 140 },
            { title: "任务类型", dataIndex: "business_type", width: 100, render: (value: string) => <EnumTag domain="businessType" value={value} /> },
            { title: "需求截止时间", dataIndex: "expires_at", width: 160, render: (value: string | null) => <DateTimeValue value={value} /> },
          ]}
        />}
    </Space>
  </Modal>;
}
