import type { ThemeConfig } from "antd";

// Adapted from MMOS mmos-theme.js; presentation tokens have no business dependencies.
export const enterpriseTheme: ThemeConfig = {
  token: {
    colorPrimary: "#6250d7",
    colorSuccess: "#15803d",
    colorWarning: "#b45309",
    colorError: "#b91c1c",
    colorText: "#454c5d",
    colorTextSecondary: "#70798b",
    colorBgLayout: "#f7f8fc",
    colorBorder: "#e2e5ec",
    borderRadius: 8,
    controlHeight: 34,
    fontSize: 14,
    fontFamily:
      'Inter, "PingFang SC", "Microsoft YaHei", system-ui, sans-serif',
  },
  components: {
    Button: { fontWeight: 600, primaryShadow: "none" },
    Layout: { headerBg: "#ffffff", siderBg: "#171b2b", bodyBg: "#f7f8fc", headerHeight: 64 },
    Menu: {
      darkItemBg: "transparent",
      darkSubMenuItemBg: "transparent",
      darkItemSelectedBg: "#6250d7",
      darkItemColor: "#c4c9df",
      darkItemHoverBg: "#2b2d4b",
      itemHeight: 40,
    },
    Table: { headerBg: "#fafbfe", headerColor: "#70798b", rowHoverBg: "#f8f8fd", borderColor: "#edf0f5", cellPaddingBlock: 12 },
    Form: { itemMarginBottom: 18, labelColor: "#596171" },
  },
};
