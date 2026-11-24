import { requirementFixture } from '../../../apps/web-admin/src/test/fixtures';

export const requirementsPath = '/api/v1/annotation-projects/requirements';
export const requirementCustomers = [
  { id: 1, code: 'SYNTH-C001', name: '合成客户' },
  { id: 2, code: 'SYNTH-C002', name: '星行科技' },
  { id: 3, code: 'SYNTH-C003', name: '行知汽车' },
  { id: 4, code: 'SYNTH-C004', name: '远川智能' },
];

const profiles = {
  语音转写: { languages: '普通话', pricing_method: '计件', tool_capabilities: '使用波形编辑器切分音频，标记重叠说话和静音区间。', target_efficiency: '每人每日交付 45 分钟有效音频' },
  图像标注: { languages: '中文', pricing_method: '计件', tool_capabilities: '熟悉矩形框、多边形标注和遮挡标记，能回查低置信样本。', target_efficiency: '每人每日完成 180 张图像' },
  文本评测: { languages: '中文', pricing_method: '包时', tool_capabilities: '使用盲评工作台独立打分，记录争议样例并说明判定依据。', target_efficiency: '每人每日评测 90 组样本' },
  语料采集: { languages: '普通话', pricing_method: '包天', tool_capabilities: '熟悉录音设备校准、授权登记和环境噪声检测。', target_efficiency: '每人每日验收 60 条录音' },
};

type Scenario = {
  id: number; name: string; type: keyof typeof profiles; customer: number; people: number;
  status: 'DRAFT' | 'INCOMPLETE' | 'AVAILABLE' | 'CLAIMING' | 'CLAIMED' | 'OFFLINE';
  brief: string; owner?: string; offlineReason?: string;
};
const scenarios: Scenario[] = [
  { id: 41, name: '夜间路口行人遮挡标注', type: '图像标注', customer: 2, people: 8, status: 'AVAILABLE', brief: '标注 4,800 张夜间路口图像中的行人轮廓，区分部分遮挡与完全遮挡。' },
  { id: 42, name: '售后热线双声道转写', type: '语音转写', customer: 4, people: 6, status: 'AVAILABLE', brief: '转写 36 小时脱敏通话，分别记录客服和用户发言，保留打断与停顿。' },
  { id: 43, name: '座舱导航指令实车采集', type: '语料采集', customer: 3, people: 5, status: 'AVAILABLE', brief: '采集 1,200 条导航指令，覆盖开窗、空调和背景音乐三类环境。' },
  { id: 44, name: '知识库回答证据一致性评测', type: '文本评测', customer: 4, people: 4, status: 'CLAIMING', owner: '林清', brief: '核查 2,400 组回答能否由引用段落支持，并摘录支持或矛盾的原句。' },
  { id: 45, name: '停车场地面箭头多边形标注', type: '图像标注', customer: 3, people: 7, status: 'CLAIMING', owner: '周然', brief: '对地下车库 3,600 张图像勾画方向箭头，单列反光和磨损样例。' },
  { id: 46, name: '车载空调多轮指令转写', type: '语音转写', customer: 3, people: 5, status: 'CLAIMED', owner: '沈晓', brief: '按说话轮次切分 28 小时实车录音，复核温度、风量和位置词。' },
  { id: 47, name: '商品检索结果相关性评测', type: '文本评测', customer: 4, people: 9, status: 'CLAIMED', owner: '陈宁', brief: '按四级相关性评测 5,000 组搜索词与商品描述，复核品牌和规格歧义。' },
  { id: 48, name: '雨天车道线断点复核', type: '图像标注', customer: 2, people: 6, status: 'OFFLINE', offlineReason: '客户更换摄像头标定参数，暂停本批次。', brief: '复核雨天行车图像中的断续车道线，标记积水反光造成的伪边界。' },
  { id: 49, name: '家庭远场唤醒词采集', type: '语料采集', customer: 1, people: 4, status: 'OFFLINE', offlineReason: '本轮场地配额已由客户内部团队补齐。', brief: '在客厅与厨房两类环境采集唤醒词，交付录音及距离、噪声标签。' },
  { id: 50, name: '产品说明书问答可读性评测', type: '文本评测', customer: 1, people: 3, status: 'DRAFT', brief: '先试评 150 组问答，比较操作步骤的完整性和新用户理解难度。' },
  { id: 51, name: '物流分拣面单区域标注', type: '图像标注', customer: 2, people: 5, status: 'INCOMPLETE', brief: '定位脱敏面单中的条码和分拣区块，客户待确认模糊图像的验收阈值。' },
  { id: 52, name: '展厅讲解音频分段转写', type: '语音转写', customer: 1, people: 3, status: 'INCOMPLETE', brief: '按展项切分并转写讲解录音，首批术语表和验收阈值待客户补充。' },
];

export const requirementSamples = scenarios.map((s) => {
  const customer = requirementCustomers.find(c => c.id === s.customer)!;
  const editable = s.status === 'DRAFT' || s.status === 'INCOMPLETE';
  const offline = s.status === 'OFFLINE';
  return {
    ...requirementFixture, ...profiles[s.type],
    id: s.id, name: s.name, requirement_code: 'REQ-202611-' + s.id, status: s.status,
    customer_id: customer.id, customer_name: customer.name, customer_code: customer.code,
    flow_revision: 7, business_type: s.type, business_tags: s.type, confidentiality_level: s.type === '语料采集' ? 'L2' : 'L3',
    source_text: s.brief, domain_knowledge: s.brief.split('，')[0], headcount: s.people,
    personnel_profile: '有' + s.type + '经验，能够独立完成首批样例并记录争议项。',
    personnel_level: s.people > 5 ? '熟练' : '中级', daily_hours: '每日 6 小时',
    accepts_part_time: s.type !== '语料采集', expected_city: s.type === '语料采集' ? '苏州' : '杭州或远程',
    target_accuracy: s.status === 'INCOMPLETE' ? '' : '抽检通过率 ≥ 97%',
    claim_deadline: null, expires_at: editable ? null : '2026-11-' + (25 + s.id % 5) + 'T18:00:00+08:00',
    resource_start_date: '2026-12-01', resource_end_date: '2026-12-' + (15 + s.people),
    claim: s.owner ? { application_id: 200 + s.id, claimant_name: s.owner, claimed_at: '2026-11-19T10:00:00+08:00', application_status: s.status === 'CLAIMED' ? 'APPROVED' : 'SUBMITTED' } : null,
    can_edit: editable, can_submit: s.status === 'DRAFT', can_claim: s.status === 'AVAILABLE',
    can_relist: offline, can_unpublish: s.status === 'AVAILABLE', unpublished_at: offline ? '2026-11-21T16:30:00+08:00' : null,
    unpublish_source: offline ? 'MANUAL' : '', unpublish_reason: s.offlineReason ?? '',
  };
});
