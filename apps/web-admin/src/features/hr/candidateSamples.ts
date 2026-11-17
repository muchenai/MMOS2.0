export type CandidateSample = {
  id: string;
  name: string;
  recruitmentNumber: string;
  arrivalDate: string;
  department: string;
  project: string;
  role: string;
  firstDayStatus: string;
  partTime: boolean | null;
};

const names = ["林小满", "周以宁", "陈予安", "许知远", "顾星禾", "宋初晴", "唐雨晨", "方一诺", "苏子墨"];
const roles = [
  { name: "数据标注", partTime: false },
  { name: "质检", partTime: false },
  { name: "兼职标注", partTime: true },
  { name: "待核对", partTime: null },
];

// 生成虚构候选人，覆盖同名、跨日、岗位分流和招聘编号异常。
export const candidateSamples: CandidateSample[] = Array.from({ length: 36 }, (_, index) => {
  const role = roles[index % roles.length];
  return {
    id: `sample-${index + 1}`,
    name: names[index % names.length],
    recruitmentNumber: index % 11 === 0 ? "" : `DEMO-${String(index === 12 ? 1 : index).padStart(3, "0")}`,
    arrivalDate: `2026-11-${String(7 + index % 6).padStart(2, "0")}`,
    department: ["交付部", "质量部", "项目运营部"][index % 3],
    project: ["语音标注演示", "文本质检演示", "图像采集演示"][index % 3],
    role: role.name,
    firstDayStatus: ["培训中", "通过", "培训中－淘汰", "待确定", "未参培"][index % 5],
    partTime: role.partTime,
  };
});
