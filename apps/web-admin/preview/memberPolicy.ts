const groups = {
  read: { project_read: '项目资料', trial_read: '查看试标', weekly_read: '查看周报', output_read: '查看产出', acceptance_read: '查看验收', recruitment_read: '查看招聘' },
  write: { trial_pass: '试标成功', trial_fail: '试标失败', trial_review: '试标复盘', output_config: '配置产出', acceptance: '发起验收', recruitment: '发起招聘' },
  amount: { quote: '报价', value: '产值', cost: '成本', profit: '利润', invoice: '开票', receipt: '回款' },
} as const;

export function memberPolicy() {
  const actions = (Object.keys(groups) as (keyof typeof groups)[]).flatMap(kind =>
    Object.entries(groups[kind]).map(([key,label]) => ({key,label,kind,delegable:true,pa_allowed:true,qa_allowed:kind !== 'write'})));
  const reads = Object.keys(groups.read);
  const defaults = { PA:[...reads,...Object.keys(groups.amount)], QA:[...reads] };
  const members = (['PA','QA'] as const).map((role,i) => ({
    person_id:10+i, name:i?'许安':'陈宁', roles:[role], blocked:[], independent:[], overrides:{}, effective:[...defaults[role]],
  }));
  return {version:1,actions,defaults,members};
}
