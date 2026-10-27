import { erpApi } from '../../shared/api/client';
import { result, type Schema } from '../projects/api';

export const positionCostApi = {
  list: (query: Schema['PositionCostQuery'], signal: AbortSignal) => result(erpApi.GET('/api/v1/payroll/position-costs', { params: { query }, signal })),
  create: (body: Schema['PositionCostCreate']) => result(erpApi.POST('/api/v1/payroll/position-costs/versions', { body })),
  import: (body: Schema['PositionCostImport']) => result(erpApi.POST('/api/v1/payroll/position-costs/import', { body })),
};
