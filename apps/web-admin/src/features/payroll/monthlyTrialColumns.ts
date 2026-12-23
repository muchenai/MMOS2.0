export const adjustmentColumns = {
  AM: '待岗补贴', AQ: '离职赔偿金', AR: '补发金额', AS: '补发应报税金额', AT: '扣款金额',
} as const;

export const DAY_COLUMN_CODES = new Set(['L', 'M', 'N', 'O', 'P', 'Q', 'T']);
export const MONEY_COLUMN_CODES = new Set([
  'U', 'V', 'W', 'X', 'Y', 'Z',
  'AA', 'AB', 'AC', 'AD', 'AE', 'AF', 'AG', 'AH', 'AI', 'AJ', 'AK', 'AL', 'AM', 'AN', 'AO', 'AP',
  'AQ', 'AR', 'AS', 'AT', 'AU', 'AV', 'AW', 'AX', 'AY', 'AZ', 'BA', 'BB',
]);

export const trialColumns: Record<string, string> = {
  A: '备注', B: '序号', C: '员工编号', D: '招聘入职编号', E: '姓名', F: '发薪主体', G: '用工类型', H: '部门', I: '职位', J: '报税类型', K: '合同开始日',
  L: '应出勤', M: '总出勤', N: '法定计薪日', O: '计薪天数', P: '加班天数', Q: '带薪年假',
  R: '档案变动', S: '最近变动日', T: '变动前工作日', U: '变动后基础标准', V: '变动后能力标准', W: '变动后管理标准',
  X: '变动前基础标准', Y: '变动前能力标准', Z: '变动前管理标准',
  AA: '实际底薪', AB: '实际能力补贴', AC: '实际管理补贴', AD: '加班工资', AE: '带薪工资',
  AF: '出勤绩效', AG: '其他发放', AH: '项目利润提成', AI: '职能绩效', AJ: '内推奖励', AK: '专项补贴', AL: '通勤补贴', AM: adjustmentColumns.AM, AN: '稳岗补贴', AO: '培训补贴', AP: '见习补贴',
  AQ: adjustmentColumns.AQ, AR: adjustmentColumns.AR, AS: adjustmentColumns.AS, AT: adjustmentColumns.AT, AU: '报税工资', AV: '个人所得税', AW: '养老保险', AX: '医疗保险', AY: '失业保险', AZ: '公积金',
  BA: '代扣小计', BB: '实发工资',
};

// 这些提示来自算薪公式和历史备资记录。只转换系统提示，不改员工填写的备注、凭证或导出数据。
const sourceLabels: Record<string, string> = {
  benefits: '补贴', performance: '提成与绩效', insurance: '五险', training: '培训',
};

export function salaryIssueLabel(message: string) {
  return message
    .replace(/^(benefits|performance|insurance|training)(?= |：)/, key => sourceLabels[key])
    .replace('FULL_TIME 须有生效的月薪底薪；请核实末段 p_unit 与人员类型', '全职员工须配置生效中的月薪底薪，请核实薪资档案中的底薪单位与用工类型')
    .replace('INTERN 的底薪应为日薪；请核实各段 p_unit 与人员类型', '实习生底薪须按日薪配置，请核实薪资档案中的底薪单位与用工类型')
    .replace('kind 必须是 FULL_TIME、INTERN 或 PART_TIME', '员工用工类型待核对（仅支持全职、实习或兼职）')
    .replace(/\bFULL_TIME\b/g, '全职')
    .replace(/\bINTERN\b/g, '实习')
    .replace(/\bPART_TIME\b/g, '兼职')
    .replace(/\bp_unit\b/g, '底薪计薪单位')
    .replace(/\ba_unit\b/g, '能力补贴单位')
    .replace(/\bm_unit\b/g, '管理补贴单位')
    .replace(/\bDAILY\b/g, '日薪')
    .replace(/\bMONTHLY\b/g, '月薪')
    .replace(/\bdays_before_next\b/g, '分段计薪天数')
    .replace('已配置的发布件不可读或校验失败，不采用其金额', '数据无法读取或核对未通过，暂不计入工资')
    .replace(/\b(?:L|M|N|O|Q|AD|AE|BA|BB|AS|AT) (?=应出勤|出勤|法定计薪|计薪|带薪|加班|代缴|实发|补发|扣款|兼职|年假|实习生|各段)/g, '')
    .replace(/\b(AL|AN|Q|AS|AT)\b ?/g, (_, code: string) => trialColumns[code])
    .replace('现金应发不含 补发应报税金额', '现金应发不含补发应报税金额')
    .replace('代缴小计不是整分，不能自动勾稽', '代扣小计有不足 1 分的金额，请核对')
    .replace('稳岗资格已达标，但本月档案入档事实不足，不自动发放。', '已符合稳岗条件，请补齐本月薪资档案后再发放。')
    .replace(/已封口/g, '已锁定')
    .replace(/未封口/g, '未锁定')
    .replace(/封口/g, '考勤锁定');
}
