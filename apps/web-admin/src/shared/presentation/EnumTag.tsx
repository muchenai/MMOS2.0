import { ValueTag } from "@enterprise-erp/ui";
import { enumPresentation, type EnumDomain } from "./enumPresentation";

export function EnumTag({ domain, value }: { domain: EnumDomain; value: string | null | undefined }) {
  const { label, tone, rawValue } = enumPresentation(domain, value);
  return <ValueTag label={label} tone={tone} detail={rawValue ? `原始值：${rawValue}` : undefined} />;
}
