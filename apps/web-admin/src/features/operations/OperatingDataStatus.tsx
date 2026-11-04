import { ExclamationCircleOutlined, InfoCircleOutlined } from '@ant-design/icons';
import { ContextHint } from '@mmos/ui';
import { Button, Tooltip, Typography } from 'antd';
import type { Schema } from '../projects/api';
import { formatDateTime } from '../../shared/presentation/dateTime';

export function OperatingDataStatus({ summary, onExplain }: {
  summary: Schema['OperatingSummaryOut'];
  onExplain: (category: string) => void;
}) {
  return <div className="operating-data-summary">
    <div className="operating-data-statusbar">
      <div className="operating-data-overview">
        <Typography.Text>已纳入统计：<strong>{summary.project_count}</strong> 个项目</Typography.Text>
        <Tooltip trigger={['hover', 'focus', 'click']} title="含按周人工核定计费量均摊值，非每日实际产出；人工补贴、额外成本及包月周产值按公司工作日分摊。利润为经营测算值。">
          <Button type="text" size="small" icon={<InfoCircleOutlined aria-hidden />}>统计口径</Button>
        </Tooltip>
      </div>
      <div className="operating-data-hints" role="group" aria-label="数据提示">
        {(summary.source_issue_project_count ?? 0) > 0 && <ContextHint
          label="来源待核对" count={summary.source_issue_project_count} tone="warning" icon={<ExclamationCircleOutlined />}
          description={`${summary.source_issue_project_count} 个项目暂无实际数据，暂未纳入金额统计。请核对产出来源、同步状态和异常原因。`}
          action={{ label: '查看来源异常', onClick: () => onExplain('source') }}
        />}
        {(summary.unconfirmed_project_count ?? 0) > 0 && <ContextHint
          label="周报未提交" count={summary.unconfirmed_project_count} icon={<InfoCircleOutlined />}
          description={`${summary.unconfirmed_project_count} 个项目尚未提交周报${summary.unconfirmed_week_count == null ? '（业务周数量待确认）' : `，涉及 ${summary.unconfirmed_week_count} 个业务周`}。当前展示来源数据预览，提交周报不会自动修复同步或配置问题。`}
          action={{ label: '查看未提交明细', onClick: () => onExplain('unconfirmed') }}
        />}
        {summary.unconfirmed_project_count === undefined && summary.project_count > 0 && !summary.totals.value.confirmed && <ContextHint
          label="周报待确认" icon={<InfoCircleOutlined />}
          description="统计中含未提交周报预览。当前数据尚未提供确认状态明细，暂时不能确定具体数量。"
          action={{ label: '查看未提交明细', onClick: () => onExplain('unconfirmed') }}
        />}
        {(summary.incomplete_project_count ?? 0) > 0 && <ContextHint
          label="数据不完整" count={summary.incomplete_project_count} tone="warning" icon={<ExclamationCircleOutlined />}
          description={`${summary.incomplete_project_count} 个项目的数据尚不完整。部分指标仅展示可计算小计；没有可计算金额时显示短横线。请核对来源、成本配置或计算状态。`}
          action={{ label: '查看待核对原因', onClick: () => onExplain('incomplete') }}
        />}
      </div>
    </div>
    <div className="operating-data-context">
      <span>统计范围：{summary.period.start} 至 {summary.period.end}</span>
      <span>参与汇总的最早计算时间（北京时间）：{summary.computed_at ? formatDateTime(summary.computed_at) : '暂无计算结果时间'}</span>
    </div>
  </div>;
}
