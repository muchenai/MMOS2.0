import { expect, it } from "vitest";
import { recognizeRequirement } from "./recognizeRequirement";

it("preserves the deadline hour and minute in Beijing time", () => {
  expect(recognizeRequirement("抢单截止时间：2026-09-21 14:10").fields).toMatchObject({
    expires_at: "2026-09-21T14:10:00+08:00", claim_deadline: "2026-09-21",
  });
  expect(recognizeRequirement("需求截止日期：2026年9月21日 18时").fields.expires_at).toBe("2026-09-21T18:00:00+08:00");
});

it.each(["2026-09-21", "2026-02-30 18:00", "2026-09-21 25:00"])("does not invent a deadline hour: %s", (value) => {
  const result = recognizeRequirement(`需求截止时间：${value}`);
  expect(result.fields).not.toHaveProperty("expires_at");
  expect(result.warnings?.length).toBeGreaterThan(0);
});

it("separates comma-delimited labels without truncating commas inside a value", () => {
  const result = recognizeRequirement(
    "项目名称：语音标注，客户：原文客户，业务类型：标注，计价方式：计件；领域知识：语言、医学",
  );

  expect(result).toEqual({
    customerName: "原文客户",
    fields: {
      name: "语音标注",
      business_type: "标注",
      pricing_method: "计件",
      domain_knowledge: "语言、医学",
    },
  });
});

it("recognizes a requirement ID from source text", () => {
  expect(recognizeRequirement("需求ID：REQ-2026-001\n需求名称：语音标注").fields).toMatchObject({
    requirement_code: "REQ-2026-001",
    name: "语音标注",
  });
});

it.each(["按量", "按人天", "包周", "计件或包天", ""])(
  "does not fill an unsupported pricing method: %s",
  (value) => {
    expect(recognizeRequirement(`计价方式：${value}`).fields).not.toHaveProperty("pricing_method");
  },
);

it.each(["包时", "包天", "包月", "计件"])(
  "fills a supported pricing method: %s",
  (value) => {
    expect(recognizeRequirement(`计价方式： ${value} `).fields).toEqual({ pricing_method: value });
  },
);

it("recognizes space separated supplier labels, markdown links and dotted resource ranges", () => {
  const result = recognizeRequirement("项目名称：【260818豆包MoA通用生产力】评估任务 需求id：7687542852665999370 业务类型：标采 项目密级：内部-L2 业务标签：大模型/文本/评估 垂类知识：暂无标签 语言能力：暂无标签 平台工具能力：暂无标签 规则文档：[https://example.com/wiki](https://example.com/wiki) 抢单截止时间：2026-09-21 14:10 试标考试时间：~ 要求描述：具备硕士及以上学历、3 年以上行业经验。\n能够写出评分理由、问题证据。 需求人数：10 期望资源到位日期：2026.09.20 人力等级：无要求 期望城市： 资源使用周期：2026.09.21~2027.08.26 目标人效：120.00 目标准确率：80% 是否接受兼职作业：是 每日工作时长：不小于4小时");
  expect(result.fields).toMatchObject({ requirement_code: "7687542852665999370", business_type: "标采", rule_document_url: "https://example.com/wiki", claim_deadline: "2026-09-21", headcount: 10, resource_start_date: "2026-09-21", resource_end_date: "2027-08-26", target_efficiency: "120.00", target_accuracy: "80%", accepts_part_time: true, daily_hours: "不小于4小时" });
  expect(result.fields).not.toHaveProperty("confidentiality_level");
  expect(result.warnings).toContain("项目密级未能可靠识别，请手动核对。");
  expect(result.fields.personnel_profile).toBe("具备硕士及以上学历、3 年以上行业经验。\n能够写出评分理由、问题证据。");
  expect(result.fields).not.toHaveProperty("expected_city");
});

it("recognizes alternate staffing labels without confusing project ID with requirement ID", () => {
  const result = recognizeRequirement("项目名称：ByteBench工作场景评测 项目id：7667852272639299343 项目类型：标注 标采人力需求：31人 需求人数：31 期望资源到位日期：2026.09.03 项目规则：https://example.com/rules 预估数据量：500 资源使用周期：2026.09.04~2027.06.30 标采要求准确率：90% 是否接受兼职：否 每日工作时长：不限制 专业：不限制 院校等级：不限制 学历学位要求：不限制 性别要求：不限制 工作地点要求：不限制 年龄段要求：不限制 数据密级要求：L4（限制作业场地,试标和作业必须满足该数据密级要求场地）");
  expect(result.fields).toMatchObject({ name: "ByteBench工作场景评测", business_type: "标注", headcount: 31, resource_start_date: "2026-09-04", resource_end_date: "2027-06-30", accepts_part_time: false, target_accuracy: "90%", expected_city: "不限制" });
  expect(result.fields).not.toHaveProperty("requirement_code");
  expect(result.fields.personnel_profile).toContain("学历学位要求：不限制");
});

it("keeps numbered multiline staffing descriptions and does not guess ambiguous dates or prices", () => {
  const result = recognizeRequirement("T4-wb评测集人工标注-包人月-20260828】辛苦跟进，若有问题，及时沟通。\n🎯试标要求：\n试标反馈：试标数据、报价（元/人/月）\n试标截止时间：2026年9月7号10：00前\n🎯业务要求：\n1、试标量级：4题\n2、结算模式：包人月3\n3、需求人力量级：10人\n4、服务周期：6个月\n5、准确率要求：98%\n6、期望人员到岗时间：9月17日前\n7、出勤安排：早10晚7，上五休二\n8、人力要求：\n1）学历&专业要求：本科及以上\n能力：Python、JavaScript\n经验：大模型标注经验\n技能：信息检索能力强；熟悉 AI 工具。\n具备2-3年工作经历。\n9、试标数据：TB1291755025653895168T0420\n10、试标规则及注意事项：参见企鹅智达平台");
  expect(result.fields).toMatchObject({ name: "T4-wb评测集人工标注-包人月-20260828", headcount: 10, target_accuracy: "98%", daily_hours: "早10晚7，上五休二" });
  expect(result.fields.personnel_profile).toContain("技能：信息检索能力强；熟悉 AI 工具。");
  expect(result.fields.personnel_profile).not.toContain("试标数据");
  expect(result.fields).not.toHaveProperty("claim_deadline");
  expect(result.fields).not.toHaveProperty("resource_start_date");
  expect(result.fields).not.toHaveProperty("pricing_method");
});

it.each(["2026.02.30~2026.03.01", "2026.10.01~2026.09.01", "9月1日~9月30日"])("does not invent invalid resource dates: %s", (range) => {
  const result = recognizeRequirement(`资源使用周期：${range}`);
  expect(result.fields).not.toHaveProperty("resource_start_date");
  expect(result.warnings?.length).toBeGreaterThan(0);
});
it("warns about conflicting aliases and preserves the first value", () => {
  const result = recognizeRequirement("标采人力需求：31人 需求人数：10");
  expect(result.fields.headcount).toBe(31);
  expect(result.warnings).toContain("需求人数出现不同值，已保留首个值，请核对。");
});
it("normalizes unambiguous person-month pricing and rejects unsafe document links", () => {
  expect(recognizeRequirement("结算模式：包人月").fields.pricing_method).toBe("包月");
  expect(recognizeRequirement("项目规则：[规则](javascript:alert(1))").fields).not.toHaveProperty("rule_document_url");
});

it.each(["L1", "L2", "L3", "L4"])("recognizes only an explicit supported security level: %s", (value) => {
  expect(recognizeRequirement(`项目密级：${value}`).fields.confidentiality_level).toBe(value);
});
