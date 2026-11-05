import { useState } from "react";
import { Button, Checkbox, Space, Table } from "antd";
export type RemovalCandidate = {
  id: number;
  version: number;
  name: string;
  target_name: string;
};
export function MonthRemovalConfirmation({
  token,
  rows,
  pending,
  onConfirm,
}: {
  token: string;
  rows: RemovalCandidate[];
  pending: boolean;
  onConfirm: (rows: { id: number; version: number }[]) => void;
}) {
  const [selection, setSelection] = useState<{ token: string; keys: string[] }>(
    { token, keys: [] },
  );
  const fingerprint = `${token}:${rows.map((row) => `${row.id}@${row.version}`).join(",")}`;
  const selected = selection.token === fingerprint ? selection.keys : [];
  return (
    <Space orientation="vertical" style={{ width: "100%" }}>
      {rows.length > 0 && (
        <div className="attendance-removal-heading">
          <h3>源表缺失记录</h3>
          <p className="attendance-month-note">
            以下 {rows.length}{" "}
            条已生效记录在源表中缺失，默认全部保留。勾选后才会随本次变更移除，逾期时提交人事审核。
          </p>
        </div>
      )}
      {rows.length > 0 && (
        <Table
          size="small"
          rowKey="id"
          dataSource={rows}
          scroll={{ x: 560, y: 280 }}
          pagination={{ pageSize: 10, showSizeChanger: false }}
          columns={[
            {
              title: "确认移除",
              render: (_, row) => (
                <Checkbox
                  aria-label={`移除 ${row.name} ${row.target_name}`}
                  disabled={pending}
                  checked={selected.includes(`${row.id}@${row.version}`)}
                  onChange={(event) =>
                    setSelection({
                      token: fingerprint,
                      keys: event.target.checked
                        ? [...selected, `${row.id}@${row.version}`]
                        : selected.filter(
                            (key) => key !== `${row.id}@${row.version}`,
                          ),
                    })
                  }
                />
              ),
            },
            { title: "姓名", dataIndex: "name" },
            { title: "归集对象", dataIndex: "target_name" },
            { title: "有效版本", dataIndex: "version" },
          ]}
        />
      )}
      <div className="attendance-submit-actions">
        <span className="attendance-month-note">
          本次拟移除 {selected.length} 条，保留缺失记录{" "}
          {rows.length - selected.length} 条
        </span>
        <Button
          type="primary"
          disabled={pending}
          loading={pending}
          onClick={() =>
            onConfirm(
              rows
                .filter((row) => selected.includes(`${row.id}@${row.version}`))
                .map(({ id, version }) => ({ id, version })),
            )
          }
        >
          确认本次变更
        </Button>
      </div>
    </Space>
  );
}
