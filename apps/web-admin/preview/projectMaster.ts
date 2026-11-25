import { projectFixture } from '../src/test/fixtures';

export const projectMasterPath = '/api/v1/annotation-projects/projects';

const batches = [
  { customer_id: 2, customer_name: '星行科技', business_type: '图像标注', names: [
    '雨夜行人轮廓分割', '园区车辆轨迹复核', '逆光交通标志识别', '仓库货架空位检测',
    '街景路缘线标注', '施工围挡实例分割', '冷链包裹外观质检', '路口非机动车分类',
  ] },
  { customer_id: 3, customer_name: '行知汽车', business_type: '语音标注', names: [
    '座舱空调指令转写', '高速风噪语音分段', '导航地名发音校对', '车载媒体唤醒词复核',
    '后排儿童语音识别评测', '车机方言意图归类', '车门告警音频切分', '多轮导航纠错语料精标',
  ] },
  { customer_id: 4, customer_name: '远川智能', business_type: '文本标注', names: [
    '售后工单意图识别', '知识库引用依据核验', '票据字段归一化', '多语言商品属性对齐',
    '物流异常原因分类', '合同条款实体抽取', '客服摘要事实核查', '设备手册问答评测',
  ] },
];

const phases = [
  ['ESTABLISHED', '已完成立项，等待确认首批样本。'],
  ['TRIAL', '首轮试标已提交，正在复核争议样本。'],
  ['QUOTING', '试标已完成，正在核对报价口径。'],
  ['OPERATING', '按批次交付中，质检结果每日汇总。'],
  ['ACCEPTING', '交付包已提交，等待客户抽样验收。'],
];
const managers = ['林清', '周然', '沈晓'];

const ordinaryProjects = batches.flatMap(({ names, ...customer }, group) =>
  names.map((name, index) => {
    const sequence = group * 8 + index;
    const id = 101 + sequence;
    const manager = sequence % managers.length;
    const [status, key_progress] = phases[sequence % phases.length];
    const start = '2026-10-' + String(index + 8).padStart(2, '0');
    return {
      ...projectFixture, ...customer, project_id: id, project_name: name, project_code: 'MC202610' + String(id).padStart(4, '0'),
      pm_id: 7 + manager, pm_name: managers[manager], requirement_id: null, requirement_name: '',
      business_type: customer.business_type, confidentiality_level: ['L2', 'L3', 'L1'][index % 3],
      risk_level: ['低', '中', '低', '高'][index % 4], purpose: name, status, key_progress,
      started_on: start, ended_on: '2026-12-' + (10 + index), created_at: start + 'T01:00:00Z',
      updated_at: '2026-11-23T08:30:00Z',
    };
  }),
);

const parent = ordinaryProjects[0];
export const projectMasterSamples = [
  ...ordinaryProjects,
  {
    ...parent,
    project_id: 125, project_code: 'MC2026110125', project_name: '雨夜行人轮廓分割·遮挡样本复核',
    project_type: 'SUBPROJECT', non_applicable_stages: ['TRIAL'],
    parent: { project_id: parent.project_id, project_code: parent.project_code, project_name: parent.project_name },
    purpose: '复核遮挡行人样本的轮廓边界。', key_progress: '沿用父项目的标注规范，免试标，已开始复核首批样本。',
    status: 'OPERATING', started_on: '2026-11-23', created_at: '2026-11-23T01:00:00Z',
  },
];
