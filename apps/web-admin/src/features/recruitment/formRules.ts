export function exclusiveSelection(values?: string[]): string[] {
  if (!Array.isArray(values)) return [];
  if (!values.includes("不限")) return values;
  return values.at(-1) === "不限" ? ["不限"] : values.filter(value => value !== "不限");
}

function isValidIpv4(host: string): boolean {
  const parts = host.split(".");
  if (parts.length !== 4) return false;
  return parts.every(part => /^\d{1,3}$/.test(part) && Number(part) >= 0 && Number(part) <= 255);
}

function isValidIpv6(host: string): boolean {
  if (!host.startsWith("[") || !host.endsWith("]")) return false;
  const inner = host.slice(1, -1);
  return /^[0-9a-fA-F:]+$/.test(inner) && inner.includes(":");
}

function isValidDomainHost(host: string): boolean {
  if (!host.includes(".") || host.startsWith(".") || host.endsWith(".")) return false;
  const labels = host.split(".");
  if (labels.some(label => !label || label.length > 63 || !/^[a-zA-Z0-9-]+$/.test(label) || label.startsWith("-") || label.endsWith("-"))) {
    return false;
  }
  const tld = labels.at(-1) ?? "";
  return tld.length >= 2 && /[a-zA-Z]/.test(tld);
}

export function validHttpUrl(value: string): boolean {
  const trimmed = value.trim();
  if (!trimmed) return false;
  try {
    const url = new URL(trimmed);
    if (!["http:", "https:"].includes(url.protocol)) return false;
    const host = url.hostname;
    if (!host) return false;
    return isValidIpv4(host) || isValidIpv6(host) || isValidDomainHost(host);
  } catch {
    return false;
  }
}

export function validateRecruitmentDates(earliest: string, deadline: string, today: string): string | undefined {
  if (deadline < today) return "截止入项时间不得早于今天";
  if (deadline < earliest) return "截止入项时间不得早于最早入项时间";
}
