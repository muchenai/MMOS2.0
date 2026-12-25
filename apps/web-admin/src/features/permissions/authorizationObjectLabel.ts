import type { State } from "./api";
import { AUTHORIZATION_ACTION_LABELS } from "./permissionHelpers";

const MAX_LITERAL_LENGTH = 8192;
const MAX_PARSE_DEPTH = 8;

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function cleanText(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

/**
 * Safely parse a JSON object or Python dict literal (single-quoted strings, None/True/False,
 * nested lists/dicts) without code execution. Returns null on any invalid or oversized input.
 */
export function parseObjectLiteral(raw: string): Record<string, unknown> | null {
  const text = raw.trim();
  if (!text.startsWith("{") || !text.endsWith("}") || text.length > MAX_LITERAL_LENGTH) {
    return null;
  }
  try {
    const parsed: unknown = JSON.parse(text);
    if (isRecord(parsed)) return parsed;
  } catch {
    // Fall through to Python literal parser.
  }

  let pos = 0;
  const skipWs = () => {
    while (pos < text.length && /\s/.test(text[pos])) pos += 1;
  };

  const parseString = (): string | null => {
    const quote = text[pos];
    if (quote !== "'" && quote !== '"') return null;
    pos += 1;
    let out = "";
    while (pos < text.length) {
      const ch = text[pos];
      if (ch === quote) {
        pos += 1;
        return out;
      }
      if (ch === "\\") {
        pos += 1;
        if (pos >= text.length) return null;
        const esc = text[pos];
        pos += 1;
        if (esc === "n") out += "\n";
        else if (esc === "r") out += "\r";
        else if (esc === "t") out += "\t";
        else if (esc === "'" || esc === '"' || esc === "\\" || esc === "/") out += esc;
        else if (esc === "u") {
          const hex = text.slice(pos, pos + 4);
          if (!/^[0-9a-fA-F]{4}$/.test(hex)) return null;
          out += String.fromCharCode(Number.parseInt(hex, 16));
          pos += 4;
        } else {
          out += esc;
        }
        continue;
      }
      out += ch;
      pos += 1;
    }
    return null;
  };

  const parseValue = (depth: number): { ok: true; value: unknown } | { ok: false } => {
    if (depth > MAX_PARSE_DEPTH) return { ok: false };
    skipWs();
    if (pos >= text.length) return { ok: false };
    const ch = text[pos];
    if (ch === "'" || ch === '"') {
      const str = parseString();
      return str === null ? { ok: false } : { ok: true, value: str };
    }
    if (ch === "{") {
      pos += 1;
      const obj: Record<string, unknown> = {};
      skipWs();
      if (text[pos] === "}") {
        pos += 1;
        return { ok: true, value: obj };
      }
      while (pos < text.length) {
        skipWs();
        const key = parseString();
        if (key === null) return { ok: false };
        skipWs();
        if (text[pos] !== ":") return { ok: false };
        pos += 1;
        const val = parseValue(depth + 1);
        if (!val.ok) return { ok: false };
        obj[key] = val.value;
        skipWs();
        if (text[pos] === ",") {
          pos += 1;
          skipWs();
          if (text[pos] === "}") {
            pos += 1;
            return { ok: true, value: obj };
          }
          continue;
        }
        if (text[pos] === "}") {
          pos += 1;
          return { ok: true, value: obj };
        }
        return { ok: false };
      }
      return { ok: false };
    }
    if (ch === "[" || ch === "(") {
      const close = ch === "[" ? "]" : ")";
      pos += 1;
      const arr: unknown[] = [];
      skipWs();
      if (text[pos] === close) {
        pos += 1;
        return { ok: true, value: arr };
      }
      while (pos < text.length) {
        const item = parseValue(depth + 1);
        if (!item.ok) return { ok: false };
        arr.push(item.value);
        skipWs();
        if (text[pos] === ",") {
          pos += 1;
          skipWs();
          if (text[pos] === close) {
            pos += 1;
            return { ok: true, value: arr };
          }
          continue;
        }
        if (text[pos] === close) {
          pos += 1;
          return { ok: true, value: arr };
        }
        return { ok: false };
      }
      return { ok: false };
    }
    for (const [token, val] of [
      ["None", null],
      ["null", null],
      ["True", true],
      ["true", true],
      ["False", false],
      ["false", false],
    ] as const) {
      if (text.startsWith(token, pos) && !/[A-Za-z0-9_]/.test(text[pos + token.length] ?? "")) {
        pos += token.length;
        return { ok: true, value: val };
      }
    }
    const numMatch = /^-?\d+(?:\.\d+)?/.exec(text.slice(pos));
    if (numMatch) {
      pos += numMatch[0].length;
      return { ok: true, value: Number(numMatch[0]) };
    }
    return { ok: false };
  };

  const parsed = parseValue(0);
  skipWs();
  if (!parsed.ok || pos !== text.length || !isRecord(parsed.value)) {
    return null;
  }
  return parsed.value;
}

function formatTargetRecord(mapping: Record<string, unknown>, targetType?: string): string {
  const personName = cleanText(mapping.person_name);
  const employeeNo = cleanText(mapping.employee_no);
  const departmentName = cleanText(mapping.department_name);
  const positionName = cleanText(mapping.position_name);
  const fallbackName = cleanText(mapping.name);

  const personText = () => {
    if (personName && employeeNo) return `${personName}（${employeeNo}）`;
    return personName || employeeNo;
  };

  if (targetType === "person") return personText();
  if (targetType === "department") return departmentName ? `部门：${departmentName}` : "";
  if (targetType === "position") return positionName ? `职位：${positionName}` : "";
  if (targetType === "department_position") {
    return [departmentName, positionName].filter(Boolean).join(" / ");
  }

  if (personName || employeeNo) return personText();
  if (departmentName && positionName) return `${departmentName} / ${positionName}`;
  if (departmentName) return `部门：${departmentName}`;
  if (positionName) return `职位：${positionName}`;
  return fallbackName;
}

function hasNonEmptyValues(mapping: Record<string, unknown>): boolean {
  return Object.values(mapping).some(value => value !== null && value !== undefined && value !== "");
}

function formatTargetValue(rawTarget: unknown, targetType?: string): string {
  if (isRecord(rawTarget)) {
    return formatTargetRecord(rawTarget, targetType);
  }
  if (typeof rawTarget === "string") {
    const trimmed = rawTarget.trim();
    if (!trimmed) return "";
    const parsed = parseObjectLiteral(trimmed);
    if (parsed) {
      const formatted = formatTargetRecord(parsed, targetType);
      if (formatted) return formatted;
      return hasNonEmptyValues(parsed) ? trimmed : "";
    }
    return trimmed;
  }
  return "";
}

function formatRoleValue(rawRole: unknown): string {
  if (isRecord(rawRole)) {
    return cleanText(rawRole.name);
  }
  if (typeof rawRole === "string") {
    const trimmed = rawRole.trim();
    if (!trimmed) return "";
    const parsed = parseObjectLiteral(trimmed);
    if (parsed) {
      const name = cleanText(parsed.name);
      if (name) return name;
      return hasNonEmptyValues(parsed) ? trimmed : "";
    }
    return trimmed;
  }
  return "";
}

function formatExceptionLabel(person: string, effect: string): string {
  if (!person) return `人员例外（${effect}）`;
  return person.includes("（") ? `${person} · ${effect}` : `${person}（${effect}）`;
}

function sanitizeRawObjectLabel(raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed.includes("{")) return trimmed;

  const arrowIdx = trimmed.indexOf(" → ");
  if (arrowIdx !== -1) {
    const leftRaw = trimmed.slice(0, arrowIdx).trim();
    const rightRaw = trimmed.slice(arrowIdx + 3).trim();
    const left = formatTargetValue(leftRaw);
    const right = formatRoleValue(rightRaw);
    if (left !== leftRaw || right !== rightRaw) {
      if (left && right) return `${left} → ${right}`;
      return left || right || trimmed;
    }
  }

  const exceptionMatch = /^(\{[\s\S]*\})（(明确禁止|额外授予)）$/.exec(trimmed);
  if (exceptionMatch) {
    const parsed = parseObjectLiteral(exceptionMatch[1]);
    if (parsed) {
      const target = formatTargetRecord(parsed, "person");
      if (target) return formatExceptionLabel(target, exceptionMatch[2]);
    }
  }

  const parsed = parseObjectLiteral(trimmed);
  if (parsed) {
    const target = formatTargetRecord(parsed);
    if (target) return target;
    const roleName = cleanText(parsed.name);
    if (roleName) return roleName;
  }
  return trimmed;
}

export function formatAuthorizationObjectLabel(row: State["events"][number]): string {
  if (row.object_label?.trim()) {
    return sanitizeRawObjectLabel(row.object_label);
  }
  const afterCfg = (row.after as { configuration?: Record<string, unknown> } | undefined)?.configuration;
  const beforeCfg = (row.before as { configuration?: Record<string, unknown> } | undefined)?.configuration;
  const cfg = (afterCfg && Object.keys(afterCfg).length > 0 && !afterCfg.archived ? afterCfg : beforeCfg) ?? {};
  const personNames = row.person_names ?? {};
  const kind = typeof cfg.kind === "string" ? cfg.kind : "";
  if ((!kind && typeof cfg.name === "string" && cfg.name.trim()) || (kind === "role" && typeof cfg.name === "string" && cfg.name.trim())) {
    return `角色：${cfg.name.trim()}`;
  }
  if (kind === "exception") {
    const pid = typeof cfg.person_id === "number" ? cfg.person_id : undefined;
    const target = formatTargetValue(cfg.target, "person") || (pid != null ? personNames[pid] ?? "" : "");
    const effect = cfg.effect === "deny" ? "明确禁止" : "额外授予";
    return formatExceptionLabel(target, effect);
  }
  if (kind === "binding" || typeof cfg.target_type === "string") {
    const targetType = typeof cfg.target_type === "string" ? cfg.target_type : undefined;
    const pid = typeof cfg.person_id === "number" ? cfg.person_id : undefined;
    const target = formatTargetValue(cfg.target, targetType) || (pid != null ? personNames[pid] ?? "" : "");
    const role = formatRoleValue(cfg.role);
    if (target && role) return `${target} → ${role}`;
    if (target || role) return target || role;
  }
  if (kind === "batch_binding" && Array.isArray(cfg.bindings)) {
    return `批量授权（${cfg.bindings.length} 条）`;
  }
  if (kind === "batch_exception" && Array.isArray(cfg.exceptions)) {
    return `批量人员例外（${cfg.exceptions.length} 条）`;
  }
  return AUTHORIZATION_ACTION_LABELS[row.action] ?? `权限配置 #${row.object_id}`;
}
