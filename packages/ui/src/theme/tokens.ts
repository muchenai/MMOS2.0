import type { ThemeConfig } from "antd";

// Reading-first UI foundation; base colors also appear in foundation.css.
export const enterpriseTheme: ThemeConfig = {
  token: {
    colorPrimary: "#6250d7",
    colorSuccess: "#15803d",
    colorWarning: "#b45309",
    colorError: "#b91c1c",
    colorText: "#242b35",
    colorTextHeading: "#242b35",
    colorTextSecondary: "#667085",
    colorBgLayout: "#f5f6f8",
    colorBgContainer: "#ffffff",
    colorBorder: "#dde1e6",
    borderRadius: 4,
    fontWeightStrong: 600,
    controlHeight: 34,
    fontSize: 14,
    fontFamily:
      '"Microsoft YaHei UI", "PingFang SC", "Noto Sans SC", "Segoe UI", sans-serif',
  },
  components: {
    Button: { fontWeight: 500, primaryShadow: "none", defaultShadow: "none" },
    Layout: { headerBg: "#ffffff", siderBg: "#202630", bodyBg: "#f5f6f8", headerHeight: 56 },
    Menu: {
      darkItemBg: "transparent",
      darkSubMenuItemBg: "transparent",
      darkItemSelectedBg: "#393354",
      darkItemColor: "#c9ced7",
      darkItemHoverBg: "#303640",
      itemHeight: 40,
    },
    Table: { headerBg: "#f8f9fb", headerColor: "#667085", rowHoverBg: "#f1f3f6", borderColor: "#e7e9ed", cellPaddingBlock: 10 },
    Form: { itemMarginBottom: 16, labelColor: "#667085" },
  },
};
