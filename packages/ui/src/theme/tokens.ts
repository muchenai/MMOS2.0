import type { ThemeConfig } from "antd";

// Presentation tokens follow the MMOS 2.0 reference. They carry no business data.
export const enterpriseTheme: ThemeConfig = {
  token: {
    colorPrimary: "#6250d7",
    colorSuccess: "#3c9a74",
    colorWarning: "#b37a27",
    colorError: "#c46666",
    colorText: "#4d5058",
    colorTextSecondary: "#8b919c",
    colorBgLayout: "#f7f8fc",
    colorBorder: "#e4e7ee",
    borderRadius: 8,
    controlHeight: 36,
    fontSize: 13,
    fontFamily: '"DM Sans", "PingFang SC", "Microsoft YaHei", "Segoe UI", sans-serif',
  },
  components: {
    Button: { fontWeight: 600, primaryShadow: "none" },
    Table: {
      headerBg: "#fafbfe",
      headerColor: "#858d9c",
      rowHoverBg: "#f8f8fd",
      cellPaddingBlock: 12,
    },
  },
};
