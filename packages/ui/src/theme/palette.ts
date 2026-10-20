/** One visual source for Ant Design, public CSS and body-mounted portals. */
export const pearlBlueTokens = {
  color: {
    background: "#F4F8FE", surface: "#FFFFFF", subtle: "#F8FBFF", sidebar: "#F7FAFF",
    hover: "#E9F3FD", brand: "#3579F6", action: "#2268E8", actionHover: "#1B57C7", actionActive: "#1748A5",
    text: "#192A46", heading: "#101D33", muted: "#596D8B",
    border: "#E7EFF9", controlBorder: "#8194B0", divider: "#EEF3FA", cyan: "#2FC6D4", purple: "#7761F5",
    focus: "rgba(53, 121, 246, 0.16)",
  },
  status: {
    neutral: { bg: "#F3F4F6", text: "#4B5563", border: "#E5E7EB" },
    blue: { bg: "#EFF6FF", text: "#1D4ED8", border: "#BFDBFE" },
    green: { bg: "#ECFDF5", text: "#047857", border: "#A7F3D0" },
    amber: { bg: "#FFFBEB", text: "#B45309", border: "#FDE68A" },
    red: { bg: "#FEF2F2", text: "#B91C1C", border: "#FECACA" },
    purple: { bg: "#F5F3FF", text: "#6D28D9", border: "#DDD6FE" },
    cyan: { bg: "#ECFEFF", text: "#0E7490", border: "#A5F3FC" },
    orange: { bg: "#FFF7ED", text: "#C2410C", border: "#FFEDD5" },
  },
  radius: { control: 8, surface: 12, card: 16 },
  spacing: { xs: 4, sm: 8, md: 12, lg: 16, xl: 20, xxl: 24 },
  shadow: {
    card: "0 6px 24px rgba(34, 91, 170, 0.045)",
    overlay: "0 12px 40px rgba(25, 42, 70, 0.12)",
    focus: "0 0 0 3px rgba(53, 121, 246, 0.16)",
  },
  layout: { sidebar: 224, sidebarCollapsed: 72, header: 64 },
  font: '"Microsoft YaHei UI", "PingFang SC", "Noto Sans SC", "Segoe UI", sans-serif',
} as const;
