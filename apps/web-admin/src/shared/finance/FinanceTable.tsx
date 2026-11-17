import { ProjectRead } from "./projectFinancialContext";
import { useContext, type ReactNode } from "react";
import { Table as AntTable, type TableProps } from "antd";
import { canReadField, financeFieldKey, projectFinancialResponse, type FieldAccessMap, type FinanceResource } from "./fieldAccess";

/** Every protected cell uses its own row decision, including mixed-owner pages. */
export function financeTable(resource: FinanceResource) {
  return function FinancialTable<Row extends object>(props: TableProps<Row>) {
    const projectRead = useContext(ProjectRead);
    if (projectRead) return <AntTable<Row> {...props} />;
    const rows = props.dataSource?.map(row => projectFinancialResponse(resource, row));
    const columns = props.columns?.map(column => {
      if (!("dataIndex" in column) || typeof column.dataIndex !== "string") return column;
      const key = financeFieldKey(resource, column.dataIndex);
      if (!key) return column;
      return { ...column, render: (value: unknown, row: Row, index: number) => {
        const access = (row as { field_access?: FieldAccessMap }).field_access;
        return canReadField(access, key) ? column.render ? column.render(value, row, index) : value as ReactNode : "无权限";
      } };
    });
    return <AntTable<Row> {...props} dataSource={rows} columns={columns} />;
  };
}
