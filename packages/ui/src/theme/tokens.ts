import type { ThemeConfig } from "antd";

// Adapted from MMOS mmos-theme.js; presentation tokens have no business dependencies.
export const enterpriseTheme: ThemeConfig = {
  token: {
    colorPrimary: "#2563eb",
    colorSuccess: "#15803d",
    colorWarning: "#b45309",
    colorError: "#b91c1c",
    colorText: "#0f172a",
    colorTextSecondary: "#475569",
    colorBgLayout: "#f6f8fb",
    colorBorder: "#dbe3ee",
    borderRadius: 8,
    controlHeight: 40,
    fontSize: 14,
    fontFamily:
      'Inter, "PingFang SC", "Microsoft YaHei", system-ui, sans-serif',
  },
  components: {
    Button: { fontWeight: 600, primaryShadow: "none" },
    Layout: { headerBg: "#ffffff", siderBg: "#0f1b33", bodyBg: "#f6f8fb" },
    Menu: {
      darkItemBg: "#0f1b33",
      darkSubMenuItemBg: "#0f1b33",
      darkItemSelectedBg: "#2563eb",
      itemHeight: 44,
    },
    Table: { headerBg: "#f7f9fc", rowHoverBg: "#f7faff", cellPaddingBlock: 12 },
  },
};
