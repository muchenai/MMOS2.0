import { expect, it } from "vitest";
import { metricIssueLabel, metricIssueReason } from "./metricDataIssueLabels";

it("labels metric issue reasons in Chinese and never shows a bare code", () => {
  expect(metricIssueLabel("REJECTED_ROW")).toBe("该行未通过同步校验，未参与本次统计");
  expect(metricIssueLabel("NEW_REASON")).toBe("数据异常（NEW_REASON）");
});

it("adds the sync row error only to generic rejected rows", () => {
  expect(metricIssueReason({ reason: "REJECTED_ROW", error_code: "invalid_work_type" }))
    .toBe("该行未通过同步校验，未参与本次统计：工作类型不在文档规定范围内，请修正工作类型");
  expect(metricIssueReason({ reason: "REJECTED_ROW" })).toBe("该行未通过同步校验，未参与本次统计");
  expect(metricIssueReason({ reason: "REJECTED_NUMBER", error_code: "invalid_number" })).toBe("数字无效，该行未参与统计");
});
