import { useState } from "react";
import { Input, Tabs } from "antd";
import { EntityListPage } from "@enterprise-erp/ui";
import { ApplicationStageTable } from "./ApplicationStageTable";
import { AvailableRequirementsTable } from "./AvailableRequirementsTable";

export function ApplicationList({
  navigate,
  canClaim = true,
}: {
  navigate: (path: string) => void;
  canClaim?: boolean;
}) {
  const [activeStage, setActiveStage] = useState("available");
  const [search, setSearch] = useState("");

  return (
    <EntityListPage
      title="立项申请"
      description="从可承接需求发起申请，跟踪待审核及已通过项目。"
    >
      <div className="application-list-search">
        <Input.Search
          aria-label="搜索立项申请"
          placeholder="搜索项目名称、客户、PM 或项目编号"
          allowClear
          onSearch={(value) => setSearch(value.trim())}
        />
      </div>
      <Tabs
        activeKey={activeStage}
        onChange={setActiveStage}
        items={[
          {
            key: "available",
            label: "可申请的项目",
            children: (
              <div className="application-stage-content">
                <p className="application-stage-description">
                  可承接需求尚未生成项目。草稿和退回申请可从此继续填写。
                </p>
                <h2>待完善的申请</h2>
                <ApplicationStageTable
                  key={`actionable-${search}`}
                  stage="ACTIONABLE"
                  search={search}
                  navigate={navigate}
                />
                <h2>可承接需求</h2>
                <AvailableRequirementsTable
                  key={`requirements-${search}`}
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
        ]}
      />
    </EntityListPage>
  );
}
