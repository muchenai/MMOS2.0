import { useCallback, useState } from 'react';
import type { paths } from '@mmos/api-client';
import { ScrollableListPage } from '@mmos/ui';
import { Alert, DatePicker, Descriptions, Input, Space, Table, Typography } from 'antd';
import dayjs from 'dayjs';
import { erpApi } from '../../shared/api/client';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { result } from '../projects/api';
import { ResourceState } from '../projects/ResourceState';
import { useResource } from '../projects/useResource';

type Trial = paths['/api/v1/payroll/monthly-trial']['get']['responses'][200]['content']['application/json'];
type Row = Trial['items'][number];
const titles: Record<string, string> = {
  A: '备注', B: '序号', C: '员工编号', D: '招聘入职编号', E: '姓名', F: '发薪主体', G: '用工类型', H: '部门', I: '职位', J: '报税类型', K: '合同开始日',
  L: '应出勤', M: '总出勤', N: '法定计薪日', O: '计薪天数', P: '加班天数', Q: '带薪年假',
  R: '档案变动', S: '最近变动日', T: '变动前工作日', U: '变动后基础标准', V: '变动后能力标准', W: '变动后管理标准',
  X: '变动前基础标准', Y: '变动前能力标准', Z: '变动前管理标准',
  AA: '实际底薪', AB: '实际能力补贴', AC: '实际管理补贴', AD: '加班工资', AE: '带薪工资',
  AF: '出勤绩效', AG: '其他额外发放', AH: '项目利润提成', AI: '职能绩效', AJ: '内推奖励', AK: '专项补贴', AL: '通勤补贴', AM: '待岗补贴', AN: '稳岗补贴', AO: '培训补贴', AP: '见习补贴',
  AQ: '离职赔偿金', AR: '补发', AS: '补发应报税', AT: '扣款', AU: '报税工资', AV: '个人所得税', AW: '养老保险', AX: '医疗保险', AY: '失业保险', AZ: '公积金',
  BA: '代缴小计', BB: '实发工资', BC: '发薪卡（本页不提供）', BD: '开户行（本页不提供）', BE: '证件号（本页不提供）', BF: '手机号（本页不提供）',
};

function Cell({ row, code }: { row: Row; code: string }) {
  const value = row.columns[code];
  return value == null ? <Typography.Text type="secondary">—</Typography.Text> : <span>{value}</span>;
}

function TrialRows({ month, number, page, onPage }: { month: string; number: string; page: number; onPage: (page: number) => void }) {
  const size = 20;
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET('/api/v1/payroll/monthly-trial', {
    params: { query: { month, employee_no: number || undefined, offset: (page - 1) * size, limit: size } },
    signal, cache: 'no-store',
  })), [month, number, page]), { refreshOnPermissionsChanged: true });
  if (state.error || !state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const data = state.data;
  if (data.state === 'NOT_SEALED') return <Alert showIcon type="info" title={`${month} 的双线考勤尚未封口`} description="本页不读取未封口的明细，也不会把缺少考勤解释为零出勤。" />;
  return <Space orientation="vertical" style={{ width: '100%' }}>
    <Alert showIcon type="warning" title={data.state === 'EMPTY' ? '本月已封口，但考勤底表没有明细' : `核对草稿 · 考勤封口版本 V${data.cycle_version}`} description={<>
      <div>封口时间：{formatDateTime(data.sealed_at)}。横线表示待补或不适用，不等于 0。</div>
      {data.missing_sources.map(text => <div key={text}>{text}</div>)}
    </>} />
    <Table<Row> size="small" rowKey="person_id" dataSource={data.items} scroll={{ x: 1160 }}
      locale={{ emptyText: '没有匹配的核对人员' }}
      pagination={{ current: page, pageSize: size, total: data.total, showSizeChanger: false, onChange: onPage }}
      columns={[
        { title: '员工编号', dataIndex: 'employee_no' }, { title: '姓名', dataIndex: 'name' },
        ...['L', 'M', 'O', 'P', 'AA', 'AD', 'AF', 'AG', 'BB'].map(code => ({ title: `${code} ${titles[code]}`, key: code, render: (_: unknown, row: Row) => <Cell row={row} code={code} /> })),
        { title: '核对提示', render: (_: unknown, row: Row) => `${row.issues.length} 项` },
      ]}
      expandable={{ expandedRowRender: row => <Space orientation="vertical" style={{ width: '100%' }}>
        <Typography.Text>薪资标准版本：{row.profile_versions.map(v => `V${v}`).join(' → ') || '无有效版本'}</Typography.Text>
        {row.issues.length > 0 && <ul>{row.issues.map(issue => <li key={issue}>{issue}</li>)}</ul>}
        <Descriptions size="small" bordered items={Object.entries(titles).map(([code, title]) => ({ key: code, label: `${code} ${title}`, children: <Cell row={row} code={code} /> }))} />
      </Space> }} />
  </Space>;
}

export default function MonthlySalaryTrialPage() {
  const [month, setMonth] = useState(() => dayjs().subtract(1, 'month').format('YYYY-MM'));
  const [input, setInput] = useState('');
  const [number, setNumber] = useState('');
  const [page, setPage] = useState(1);
  return <ScrollableListPage title="月薪试算" filters={<Space wrap>
    <DatePicker picker="month" aria-label="工资归属月" allowClear={false} value={dayjs(`${month}-01`)} onChange={value => { if (value) { setMonth(value.format('YYYY-MM')); setPage(1); } }} />
    <Input.Search aria-label="员工编号" placeholder="精确查询员工编号" allowClear maxLength={64} value={input} onChange={event => setInput(event.target.value)} onSearch={value => { setNumber(value.trim()); setPage(1); }} />
  </Space>}>
    <TrialRows key={`${month}/${number}/${page}`} month={month} number={number} page={page} onPage={setPage} />
  </ScrollableListPage>;
}
