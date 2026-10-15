import { useState } from "react";
import { Button, Dropdown, Input } from "antd";
import { PlusOutlined } from "@ant-design/icons";
import { CommercialWorkbench } from "@mmos/ui";
import { ApplicationStageTable } from "./ApplicationStageTable";
import { ApplicationCandidatesTable } from "./ApplicationCandidatesTable";
import { ApplicationSummary } from "./WorkflowSummary";
import { ApplicationRequirementPicker } from "./ApplicationRequirementPicker";

export function ApplicationList({
  navigate,
  canClaim = true,
  canCreateSubproject = false,
}: {
  navigate: (path: string) => void;
  canClaim?: boolean;
  canCreateSubproject?: boolean;
}) {
  const [activeStage, setActiveStage] = useState("available");
  const [search, setSearch] = useState("");
  const [creating, setCreating] = useState(false);

  return (
    <CommercialWorkbench
      title="立项申请"
      description="从可承接需求发起申请，跟踪待审核及已通过项目。"
      actions={canCreateSubproject ? canClaim ? <Dropdown menu={{ items: [{ key: "ordinary", label: "普通立项" }, { key: "child", label: "子项目立项" }], onClick: ({ key }) => key === "child" ? navigate("/applications/subprojects/new") : setCreating(true) }} trigger={["click"]}><Button type="primary" icon={<PlusOutlined aria-hidden />}>发起项目立项申请</Button></Dropdown> : <Button type="primary" onClick={() => navigate("/applications/subprojects/new")}>子项目立项</Button> : canClaim && <Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={() => setCreating(true)}>发起项目立项申请</Button>}
      stats={[]}
      summary={<ApplicationSummary />}
      toolbar={
        <Input.Search
          aria-label="搜索立项申请"
          placeholder="搜索项目名称、客户、PM 或项目编号"
          allowClear
          onSearch={(value) => setSearch(value.trim())}
        />
      }
      tabs={{ activeKey: activeStage, onChange: setActiveStage, items: [
          {
            key: "available",
            label: "可申请的项目",
            children: (
              <div className="application-stage-content">
                <p className="application-stage-description">
                  可承接需求尚未生成项目。草稿和退回申请可从此继续填写。
                </p>
                <ApplicationCandidatesTable
                  key={`candidates-${search}`}
                  canClaim={canClaim}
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
                <p className="application-stage-description">已提交且待审核的申请；审核操作请前往头像旁的待办中心。</p>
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
                <p className="application-stage-description">已完成立项并已创建的项目。</p>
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
      {creating && canClaim && <ApplicationRequirementPicker navigate={navigate} onClose={() => setCreating(false)} />}
    </CommercialWorkbench>
  );
}
