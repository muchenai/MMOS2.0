import type { MouseEvent } from "react";

export function isPlainLeftClick(
  event: Pick<MouseEvent, "button" | "metaKey" | "ctrlKey" | "shiftKey" | "altKey">,
): boolean {
  return event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey;
}

export function spaLinkClick(
  href: string,
  navigate?: (path: string) => void,
): ((event: MouseEvent) => void) | undefined {
  if (!navigate) return undefined;
  return (event: MouseEvent) => {
    if (!isPlainLeftClick(event)) return;
    event.preventDefault();
    navigate(href);
  };
}

export function spaLinkProps(href: string, navigate?: (path: string) => void) {
  return {
    href,
    onClick: spaLinkClick(href, navigate),
  };
}
