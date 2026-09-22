import { lazy } from "react";
import { Typography } from "antd";
import { ObjectDetailPage } from "@enterprise-erp/ui";

const SystemBoundaryTable = lazy(() =>
  import("../features/system-overview/SystemBoundaryTable").then((module) => ({
    default: module.SystemBoundaryTable,
  })),
);

export function SystemPage() {
  return (
    <ObjectDetailPage title="系统说明">
      <Typography.Paragraph>
        为单人开发收敛的企业经营管理 ERP
      </Typography.Paragraph>
      <SystemBoundaryTable />
    </ObjectDetailPage>
  );
}
