import { ObjectDetailPage } from "@mmos/ui";
import { Empty } from "antd";

export function ReservedStagePage({ title }: { title: string }) {
  return (
    <ObjectDetailPage title={title}>
      <Empty />
    </ObjectDetailPage>
  );
}
