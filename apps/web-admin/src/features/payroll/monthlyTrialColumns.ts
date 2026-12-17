export const adjustmentColumns = {
  AM: '待岗补贴', AQ: '离职赔偿金', AR: '补发', AS: '补发应报税', AT: '扣款',
} as const;

export const trialColumns: Record<string, string> = {
  A: '备注', B: '序号', C: '员工编号', D: '招聘入职编号', E: '姓名', F: '发薪主体', G: '用工类型', H: '部门', I: '职位', J: '报税类型', K: '合同开始日',
  L: '应出勤', M: '总出勤', N: '法定计薪日', O: '计薪天数', P: '加班天数', Q: '带薪年假',
  R: '档案变动', S: '最近变动日', T: '变动前工作日', U: '变动后基础标准', V: '变动后能力标准', W: '变动后管理标准',
  X: '变动前基础标准', Y: '变动前能力标准', Z: '变动前管理标准',
  AA: '实际底薪', AB: '实际能力补贴', AC: '实际管理补贴', AD: '加班工资', AE: '带薪工资',
  AF: '出勤绩效', AG: '其他额外发放', AH: '项目利润提成', AI: '职能绩效', AJ: '内推奖励', AK: '专项补贴', AL: '通勤补贴', AM: adjustmentColumns.AM, AN: '稳岗补贴', AO: '培训补贴', AP: '见习补贴',
  AQ: adjustmentColumns.AQ, AR: adjustmentColumns.AR, AS: adjustmentColumns.AS, AT: adjustmentColumns.AT, AU: '报税工资', AV: '个人所得税', AW: '养老保险', AX: '医疗保险', AY: '失业保险', AZ: '公积金',
  BA: '代缴小计', BB: '实发工资',
};
