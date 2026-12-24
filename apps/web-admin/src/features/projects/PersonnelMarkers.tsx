import { Flex, Tag } from 'antd';
import type { Schema } from './api';
import { anomalyLabels, trainingStageLabels } from './personnelPresentation';

type Row = Schema['ProjectPersonnelSummaryRow'];

export function PersonnelMarkers({ row }: { row: Pick<Row, 'training_stage' | 'onboarding_anomalies' | 'special_plans'> }) {
  const hasMarkers = Boolean(
    row.training_stage || row.onboarding_anomalies?.length || row.special_plans?.length,
  );
  if (!hasMarkers) return <span>—</span>;
  return <Flex wrap gap={4}>
    {row.training_stage && <Tag color="blue">{trainingStageLabels[row.training_stage] ?? row.training_stage}</Tag>}
    {row.onboarding_anomalies?.map(value => <Tag color="orange" key={value}>{anomalyLabels[value] ?? value}</Tag>)}
    {row.special_plans?.map(value => <Tag color="purple" key={value}>{value}</Tag>)}
  </Flex>;
}
