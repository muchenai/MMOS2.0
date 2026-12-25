import { expect, it } from "vitest";
import type { State } from "./api";
import { formatAuthorizationObjectLabel, parseObjectLiteral } from "./authorizationObjectLabel";

type EventRow = State["events"][number];

function makeEvent(overrides: Partial<EventRow> = {}): EventRow {
  return {
    id: 1,
    actor_id: 1,
    actor_name: "管理员",
    action: "authorization.deleted",
    object_id: 42,
    object_label: "",
    before: {},
    after: {},
    reason: "测试",
    created_at: "2026-12-22T04:36:00Z",
    person_names: {},
    ...overrides,
  };
}

it("safely parses Python dict literals and JSON objects while rejecting invalid text", () => {
  expect(
    parseObjectLiteral(
      "{'employee_no': 'MCE000000000003', 'person_name': '刘纯洁1', 'department_name': None, 'position_name': None}",
    ),
  ).toEqual({
    employee_no: "MCE000000000003",
    person_name: "刘纯洁1",
    department_name: null,
    position_name: null,
  });
  expect(parseObjectLiteral('{"person_name": "张三", "active": true}')).toEqual({
    person_name: "张三",
    active: true,
  });
  expect(parseObjectLiteral("{broken_python_dict")).toBeNull();
  expect(parseObjectLiteral("plain text")).toBeNull();
});

it("formats raw Python dict text in historical object_label into readable Chinese labels", () => {
  const row = makeEvent({
    object_label:
      "{'employee_no': 'MCE000000000003', 'person_name': '刘纯洁1', 'position_name': None, 'department_name': None} → {'id': 7, 'name': '项目复核', 'is_active': True, 'permission_codes': ['annotation.view_project']}",
  });
  expect(formatAuthorizationObjectLabel(row)).toBe("刘纯洁1（MCE000000000003） → 项目复核");

  const standalone = makeEvent({
    object_label: "{'employee_no': 'MCE000000000003', 'person_name': '刘纯洁1'}",
  });
  expect(formatAuthorizationObjectLabel(standalone)).toBe("刘纯洁1（MCE000000000003）");

  const exceptionRow = makeEvent({
    object_label: "{'employee_no': 'MCE000000000003', 'person_name': '刘纯洁1'}（明确禁止）",
  });
  expect(formatAuthorizationObjectLabel(exceptionRow)).toBe("刘纯洁1（MCE000000000003） · 明确禁止");
});

it("formats archived binding and exception snapshots from before.configuration when object_label is empty", () => {
  const deletedBinding = makeEvent({
    before: {
      configuration: {
        kind: "binding",
        target_type: "person",
        target: {
          person_name: "刘纯洁1",
          employee_no: "MCE000000000003",
          department_name: null,
          position_name: null,
        },
        role: { id: 3, name: "标注专员" },
      },
    },
    after: { configuration: { kind: "binding", id: 42, archived: true } },
  });
  expect(formatAuthorizationObjectLabel(deletedBinding)).toBe("刘纯洁1（MCE000000000003） → 标注专员");

  const deletedDeptBinding = makeEvent({
    before: {
      configuration: {
        kind: "binding",
        target_type: "department",
        target: { department_name: "质控中心", person_name: null, employee_no: null, position_name: null },
        role: { id: 3, name: "项目查看" },
      },
    },
    after: { configuration: { kind: "binding", id: 43, archived: true } },
  });
  expect(formatAuthorizationObjectLabel(deletedDeptBinding)).toBe("部门：质控中心 → 项目查看");

  const deletedException = makeEvent({
    before: {
      configuration: {
        kind: "exception",
        effect: "deny",
        target: { person_name: "刘纯洁1", employee_no: "MCE000000000003" },
      },
    },
    after: { configuration: { kind: "exception", id: 44, archived: true } },
  });
  expect(formatAuthorizationObjectLabel(deletedException)).toBe("刘纯洁1（MCE000000000003） · 明确禁止");
});

it("preserves normal labels and degrades safely on unparseable text", () => {
  expect(formatAuthorizationObjectLabel(makeEvent({ object_label: "王核验 · 项目复核" }))).toBe("王核验 · 项目复核");
  expect(formatAuthorizationObjectLabel(makeEvent({ object_label: "{unparseable_dict" }))).toBe("{unparseable_dict");
});
