import { ValueTag } from "@mmos/ui";
import { enumPresentation, type EnumDomain } from "./enumPresentation";

export function EnumTag({ domain, value, label: displayLabel }: { domain: EnumDomain; value: string | null | undefined; label?: string }) {
  const { label, tone, rawValue } = enumPresentation(domain, value);
  return <ValueTag label={displayLabel ?? label} tone={tone} detail={rawValue ? (domain === "security" ? rawValue : `原始值：${rawValue}`) : undefined} />;
}
