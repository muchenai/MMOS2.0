import { pearlBlueTokens as tokens } from "./palette";

const px = (value: number) => `${value}px`;
const variables: Record<string, string> = {
  "mmos-bg": tokens.color.background,
  "mmos-surface": tokens.color.surface,
  "mmos-subtle": tokens.color.subtle,
  "mmos-sidebar": tokens.color.sidebar,
  "mmos-hover": tokens.color.hover,
  "mmos-text": tokens.color.text,
  "mmos-heading": tokens.color.heading,
  "mmos-muted": tokens.color.muted,
  "mmos-border": tokens.color.border,
  "mmos-control-border": tokens.color.controlBorder,
  "mmos-divider": tokens.color.divider,
  "mmos-brand": tokens.color.brand,
  "mmos-accent": tokens.color.action,
  "mmos-accent-hover": tokens.color.actionHover,
  "mmos-cyan": tokens.color.cyan,
  "mmos-purple": tokens.color.purple,
  "mmos-radius": px(tokens.radius.surface),
  "mmos-radius-control": px(tokens.radius.control),
  "mmos-radius-card": px(tokens.radius.card),
  "mmos-shadow-card": tokens.shadow.card,
  "mmos-shadow-overlay": tokens.shadow.overlay,
  "mmos-focus-ring": tokens.shadow.focus,
  "mmos-sidebar-width": px(tokens.layout.sidebar),
  "mmos-header-height": px(tokens.layout.header),
  "mmos-font": tokens.font,
};
for (const [name, value] of Object.entries(tokens.spacing)) variables[`mmos-space-${name}`] = px(value);
for (const [name, value] of Object.entries(tokens.atmosphere)) variables[`mmos-atmosphere-${name}`] = value;
for (const [tone, colors] of Object.entries(tokens.status)) {
  for (const [part, value] of Object.entries(colors)) variables[`status-${tone}-${part}`] = value;
}
const cssText = `:root {${Object.entries(variables).map(([name, value]) => `--${name}: ${value};`).join("\n")}}`;

/** Fixed internal tokens are global so dropdowns, calendars and dialogs inherit them. */
export function ThemeVariables() {
  return <style>{cssText}</style>;
}
