const fields: Record<string, string> = {
  approved_quote: '有效报价', formula_unit_price: '计算单价', unit_price: '报价单价', pricing_method: '计价方式',
  configured_output_source: '产出表配置', output_date_coverage: '部分产出未成功导入', latest_output_sync: '最新产出同步',
  source_mapping: '产出表映射版本', output_fact: '产出记录版本', business_date: '当前日期的计算结果',
  project_week_source: '该项目本周来源数据', current_role: '人员当前岗位', hourly_cost: '岗位小时成本',
  external_rate: '外部人员单价', cost_pricing_method: '人员成本结算方式', external_person_type: '外部人员类别', external_pricing_method: '外部成本方式', source_kind: '内外部人员身份',
  qc_passed_quantity: '质检通过量', effective_quantity: '有效产出量', output_quantity: '产出量', automatic_quantity: '系统产值计费量',
  attendance_hours: '出勤工时', settlement_hours: '结算工时', trial_cost: '试标成本', subsidy: '本周补贴', extra_cost: '本周额外成本',
  company_calendar: '公司工作日历', company_working_days: '本周工作日', monthly_days: '客户要求出勤天数',
  source_quantity: '产出数量单位与计价方式', first_submission_month: '首次提交月份', value: '产值', cost: '成本', profit: '利润', margin: '利润率',
  headcount: '人员统计依据', online_intern_empty_or_operand: '线上实习生原公式的空条件',
  daily_value: '日度产值分摊', daily_cost: '日度成本分摊', daily_profit: '日度利润',
};
export function operatingIssueLabel(code: string) {
  if (code === 'missing:deferred_quote') return '待补报价（暂未核算产值）';
  if (code === 'missing:actual_attendance_source') return '有效出勤来源待核对';
  if (code === 'missing:approved_pay') return '核定薪资或有效出勤待补';
  if (code === 'missing:external_settlement') return '外部结算待核对';
  if (code === 'missing:acceptance_tax') return '验收税额待核对';
  if (code === 'missing:invoice_net_amount') return '发票不含税金额待核对';
  if (code === 'inconsistent:invoice_allocations') return '开票分配金额待核对';
  if (code === 'trial:start_missing') return '试标开始日期待补';
  if (code === 'missing:monthly_cost_label') return '待补标签';
  if (code === 'missing:monthly_cost_rate') return '取价待核对';
  if (code === 'calculation:last_success') return '本次重算失败，显示上次成功结果';
  if (code === 'retained:output_sync_failure') return '本次读取失败，显示上次成功导入的数据';
  if (code === 'unknown:project_manager') return '负责人未确定';
  if (code === 'incomplete:manager_value_allocation') return '无法按本周公司工作日分摊产值';
  if (code === 'trial:failure_reason_missing') return '失败原因未提交，成本暂留项目';
  if (code === 'missing:first_submission_month') return '包月项目未提交周报，无法确定客户要求出勤天数所属月份';
  if (code === 'incomplete:approval_cost_processing') return '项目付款归集待核对';
  if (code === 'incomplete:approval_cost_date') return '项目付款日期待核对';
  if (code === 'incompatible:approval_cost_currency') return '项目付款币种不一致';
  if (code === 'source_state_unverified') return '产出来源尚未完成读取核对，暂不要求提交空周报';
  if (code === 'ambiguous:external_rate') return '外部人员费率存在冲突，请核对工作阶段和生效日期';
  if (code === 'output_after_pause_or_end') return '暂停或结束后仍有产出，请核对业务日期';
  if (code === 'status_time_unknown') return '项目状态时间记录不完整，请核对';
  if (code === 'status_date_conflict') return '结束日期与状态记录不一致，请核对';
  if (code === 'no_records') return '当前范围没有可核对的数据';
  if (code === 'day_not_ended') return '当日尚未结束';
  if (code === 'future_period') return '统计期间尚未开始';
  if (code === 'custom_range') return '自定义区间不计算环比';
  const [kind, field] = code.split(':');
  if (kind === 'calculation') return field === 'failed' ? '计算失败' : '最新数据尚未完成计算';
  if (!fields[field]) return /[\u4e00-\u9fff]/.test(code) ? code : '存在未识别的数据异常，请查看异常详情';
  const prefix: Record<string, string> = { missing: '缺少', missing_column: '来源表缺少字段：', invalid: '格式无效：', incomplete: '需要核对：', stale: '需要更新：', unknown: '无法确定', unconfirmed: '尚待确认：', ambiguous: '存在多条匹配：', zero: '当前为零，不能计算比例：', unit_conflict: '单位不一致：' };
  return (prefix[kind] ?? '需核对：') + fields[field];
}
