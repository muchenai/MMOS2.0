import { useMemo, useState } from "react";
import { Button, DatePicker, Input, Pagination, Space, Table } from "antd";
import type { Dayjs } from "dayjs";
import { ScrollableListPage } from "@mmos/ui";

type TabKey = "open" | "closed";

interface DemoRow {
  id: number;
  name: string;
  owner: string;
  openedOn: string;
  amount: number;
  status: TabKey;
}

const PAGE_SIZE = 20;

const rows: DemoRow[] = Array.from({ length: 40 }, (_, index) => {
  const day = String((index % 27) + 1).padStart(2, "0");
  return {
    id: index + 1,
    name: `示例事项 ${index + 1}`,
    owner: index % 2 === 0 ? "林可" : "周衡",
    openedOn: `2026-10-${day}`,
    amount: (index + 1) * 1280.5,
    status: index % 3 === 0 ? "closed" : "open",
  };
});

function inRange(value: string, range: [Dayjs, Dayjs] | null) {
  if (!range) return true;
  const [start, end] = range;
  return value >= start.format("YYYY-MM-DD") && value <= end.format("YYYY-MM-DD");
}

export function ScrollableListDemoPage() {
  const [tab, setTab] = useState<TabKey>("open");
  const [keyword, setKeyword] = useState("");
  const [appliedKeyword, setAppliedKeyword] = useState("");
  const [range, setRange] = useState<[Dayjs, Dayjs] | null>(null);
  const [page, setPage] = useState(1);

  const filtered = useMemo(
    () => rows.filter(row =>
      row.status === tab
      && inRange(row.openedOn, range)
      && (row.name.includes(appliedKeyword) || row.owner.includes(appliedKeyword)),
    ),
    [tab, range, appliedKeyword],
  );
  const current = Math.min(page, Math.max(1, Math.ceil(filtered.length / PAGE_SIZE)));
  const visible = filtered.slice((current - 1) * PAGE_SIZE, current * PAGE_SIZE);

  return (
    <ScrollableListPage
      title="局部滚动列表示例"
      activeKey={tab}
      onTabChange={key => { setTab(key as TabKey); setPage(1); }}
      tabs={[
        { key: "open", label: "进行中" },
        { key: "closed", label: "已关闭" },
      ]}
      actions={(
        <Space>
          <Button>导出</Button>
          <Button type="primary">新建</Button>
        </Space>
      )}
      filters={(
        <Space wrap>
          <DatePicker.RangePicker
            aria-label="日期范围"
            value={range}
            onChange={value => {
              setRange(value?.[0] && value[1] ? [value[0], value[1]] : null);
              setPage(1);
            }}
          />
          <Input.Search
            allowClear
            placeholder="名称或负责人"
            value={keyword}
            onChange={event => setKeyword(event.target.value)}
            onSearch={value => { setAppliedKeyword(value.trim()); setPage(1); }}
            enterButton={<Button aria-label="搜索事项">搜索</Button>}
          />
        </Space>
      )}
      footer={(
        <Pagination
          current={current}
          pageSize={PAGE_SIZE}
          total={filtered.length}
          showSizeChanger={false}
          onChange={setPage}
        />
      )}
    >
      <Table<DemoRow>
        rowKey="id"
        bordered
        dataSource={visible}
        pagination={false}
        scroll={{ x: 960 }}
        locale={{ emptyText: "没有符合条件的事项" }}
        columns={[
          { title: "名称", dataIndex: "name" },
          { title: "负责人", dataIndex: "owner", width: 120 },
          { title: "日期", dataIndex: "openedOn", width: 140 },
          {
            title: "金额",
            dataIndex: "amount",
            width: 160,
            align: "right",
            render: (value: number) => value.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
          },
          {
            title: "操作",
            key: "actions",
            width: 96,
            render: (_, row) => <Button type="link">查看 {row.name}</Button>,
          },
        ]}
      />
    </ScrollableListPage>
  );
}
