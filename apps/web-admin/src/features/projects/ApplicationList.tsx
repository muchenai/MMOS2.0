import { usePilotFilters } from "../../shared/navigation/pilotNavigation";
import { useState } from "react";
import { Button, Dropdown, Input } from "antd";
import { PlusOutlined } from "@ant-design/icons";
import { CommercialWorkbench } from "@mmos/ui";
import { ApplicationStageTable } from "./ApplicationStageTable";
import { ApplicationCandidatesTable } from "./ApplicationCandidatesTable";
import { ApplicationRequirementPicker } from "./ApplicationRequirementPicker";
import { PmoApplicationPicker } from "./PmoApplicationPicker";

export function ApplicationList({
  navigate,
  canClaim = true,
  canCreateSubproject = false,
  canPmoInitiate = false,
}: {
  navigate: (path: string) => void;
  canClaim?: boolean;
  canCreateSubproject?: boolean;
  canPmoInitiate?: boolean;
}) {
  const [{ stage: activeStage, search }, setFilters] = usePilotFilters("applications");
  const [typedSearch, setTypedSearch] = useState(search);
  const [creating, setCreating] = useState<"PM" | "PMO" | null>(null);
  const openCreation = () => setCreating(canPmoInitiate ? "PMO" : "PM");

  return (
    <CommercialWorkbench
      title="立项申请"
      description=""
      actions={canPmoInitiate ? canCreateSubproject ? <Dropdown menu={{ items: [{ key: "ordinary", label: "普通立项" }, { key: "child", label: "子项目立项" }], onClick: ({ key }) => key === "child" ? navigate("/applications/pmo/subprojects/new") : openCreation() }} trigger={["click"]}><Button type="primary" icon={<PlusOutlined aria-hidden />}>发起项目立项申请</Button></Dropdown> : <Button type="primary" onClick={openCreation}>发起项目立项申请</Button> : canCreateSubproject ? canClaim ? <Dropdown menu={{ items: [{ key: "ordinary", label: "普通立项" }, { key: "child", label: "子项目立项" }], onClick: ({ key }) => key === "child" ? navigate("/applications/subprojects/new") : openCreation() }} trigger={["click"]}><Button type="primary" icon={<PlusOutlined aria-hidden />}>发起项目立项申请</Button></Dropdown> : <Button type="primary" onClick={() => navigate("/applications/subprojects/new")}>子项目立项</Button> : canClaim && <Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={openCreation}>发起项目立项申请</Button>}
      stats={[]}
      toolbar={
        <Input.Search
          aria-label="搜索立项申请"
          placeholder="搜索项目名称、客户、PM 或项目编号"
          allowClear
          value={typedSearch}
          onChange={event => setTypedSearch(event.target.value)}
          onSearch={value => setFilters(current => ({ ...current, search: value.trim() }))}
        />
      }
      tabs={{ activeKey: activeStage, onChange: stage => setFilters(current => ({ ...current, stage })), items: [
          {
            key: "available",
            label: "可申请的项目",
            children: (
              <div className="application-stage-content">
                <ApplicationCandidatesTable
                  key={`candidates-${search}`}
                  canClaim={canClaim && !canPmoInitiate}
                  pmoInitiation={canPmoInitiate}
                  search={search}
                  navigate={navigate}
                />
              </div>
            ),
          },
          {
            key: "pending",
            label: "待审核",
            children: (
              <div className="application-stage-content">
                <ApplicationStageTable
                  key={`pending-${search}`}
                  stage="PENDING"
                  search={search}
                  navigate={navigate}
                />
              </div>
            ),
          },
          {
            key: "approved",
            label: "申请通过项目",
            children: (
              <div className="application-stage-content">
                <ApplicationStageTable
                  key={`approved-${search}`}
                  stage="APPROVED"
                  search={search}
                  navigate={navigate}
                />
              </div>
            ),
          },
        ] }}
    >
      {creating === "PMO" && canPmoInitiate && <PmoApplicationPicker navigate={navigate} onClose={() => setCreating(null)} />}
      {creating === "PM" && canClaim && !canPmoInitiate && <ApplicationRequirementPicker navigate={navigate} onClose={() => setCreating(null)} />}
    </CommercialWorkbench>
  );
}
