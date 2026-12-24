import { usePilotFilters } from "../../shared/navigation/pilotNavigation";
import { usePersistedState } from "../../shared/navigation/usePersistedState";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { useCallback, useState } from "react";
import { Button, Dropdown } from "antd";
import { PlusOutlined } from "@ant-design/icons";
import { CommercialListPage } from "@mmos/ui";
import { ApplicationStageTable } from "./ApplicationStageTable";
import { ApplicationCandidatesTable } from "./ApplicationCandidatesTable";
import { ApplicationRequirementPicker } from "./ApplicationRequirementPicker";
import { PmoApplicationPicker } from "./PmoApplicationPicker";

type ApplicationPages = {
  available: number;
  pending: number;
  approved: number;
};

const DEFAULT_APPLICATION_PAGES: ApplicationPages = {
  available: 1,
  pending: 1,
  approved: 1,
};

function positivePage(raw: unknown): number {
  return typeof raw === "number" && Number.isInteger(raw) && raw >= 1 ? raw : 1;
}

function normalizeApplicationPages(raw: unknown, fallback: ApplicationPages): ApplicationPages {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return fallback;
  const obj = raw as Record<string, unknown>;
  return {
    available: positivePage(obj.available),
    pending: positivePage(obj.pending),
    approved: positivePage(obj.approved),
  };
}

export function ApplicationList({
  navigate,
  canClaim = true,
  canCreateSubproject = false,
  canPmoInitiate = false,
  unified = false,
}: {
  navigate: (path: string) => void;
  canClaim?: boolean;
  canCreateSubproject?: boolean;
  canPmoInitiate?: boolean;
  unified?: boolean;
}) {
  const [{ stage: activeStage, search }, setFilters] = usePilotFilters("applications");
  const [pages, setPages, resetPages] = usePersistedState<ApplicationPages>(
    "applications.pages",
    DEFAULT_APPLICATION_PAGES,
    { normalize: normalizeApplicationPages },
  );
  const [creating, setCreating] = useState<"PM" | "PMO" | null>(null);
  const setAvailablePage = useCallback(
    (page: number) => setPages((current) => ({ ...current, available: page })),
    [setPages],
  );
  const setPendingPage = useCallback(
    (page: number) => setPages((current) => ({ ...current, pending: page })),
    [setPages],
  );
  const setApprovedPage = useCallback(
    (page: number) => setPages((current) => ({ ...current, approved: page })),
    [setPages],
  );
  const handleSearch = (value: string) => {
    setFilters((current) => ({ ...current, search: value }));
    setPages(DEFAULT_APPLICATION_PAGES);
  };
  const clearFilters = () => {
    setFilters((current) => ({ ...current, search: "" }));
    resetPages();
  };
  const openCreation = () => unified ? navigate("/applications/new") : setCreating(canPmoInitiate ? "PMO" : "PM");
  const openSubproject = () => navigate(canPmoInitiate ? "/applications/pmo/subprojects/new" : "/applications/subprojects/new");
  const canCreateOrdinary = canPmoInitiate || canClaim;
  let createAction;
  if (unified && canCreateOrdinary) {
    createAction = <Button className="commercial-toolbar-action" type="primary" icon={<PlusOutlined aria-hidden />} onClick={openCreation}>发起项目立项申请</Button>;
  } else if (canCreateOrdinary && canCreateSubproject) {
    createAction = <Dropdown trigger={["click"]} menu={{
      items: [{ key: "ordinary", label: "主项目立项" }, { key: "child", label: "子项目立项" }],
      onClick: ({ key }) => key === "child" ? openSubproject() : openCreation(),
    }}>
      <Button className="commercial-toolbar-action" type="primary" icon={<PlusOutlined aria-hidden />}>发起项目立项申请</Button>
    </Dropdown>;
  } else if (canCreateOrdinary) {
    createAction = <Button className="commercial-toolbar-action" type="primary" icon={<PlusOutlined aria-hidden />} onClick={openCreation}>发起项目立项申请</Button>;
  } else if (canCreateSubproject) {
    createAction = <Button className="commercial-toolbar-action" type="primary" onClick={openSubproject}>子项目立项</Button>;
  }

  return (
    <CommercialListPage
      label="立项申请"
      toolbar={<>
        <ControlledSearchInput
          aria-label="搜索立项申请"
          placeholder="搜索项目名称、客户、PM 或项目编号"
          value={search}
          onSearch={handleSearch}
        />
        {search && <Button onClick={clearFilters}>清除条件</Button>}
        {createAction}
      </>}
      tabs={{ activeKey: activeStage, onChange: stage => setFilters(current => ({ ...current, stage })), items: [
          {
            key: "available",
            label: "可申请的项目",
            children: (
              <div className="application-stage-content">
                <ApplicationCandidatesTable
                  canClaim={canClaim && !canPmoInitiate}
                  pmoInitiation={canPmoInitiate}
                  search={search}
                  page={pages.available}
                  onPageChange={setAvailablePage}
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
                  stage="PENDING"
                  search={search}
                  page={pages.pending}
                  onPageChange={setPendingPage}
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
                  stage="APPROVED"
                  search={search}
                  page={pages.approved}
                  onPageChange={setApprovedPage}
                  navigate={navigate}
                />
              </div>
            ),
          },
        ] }}
    >
      {creating === "PMO" && canPmoInitiate && <PmoApplicationPicker navigate={navigate} onClose={() => setCreating(null)} />}
      {creating === "PM" && canClaim && !canPmoInitiate && <ApplicationRequirementPicker navigate={navigate} onClose={() => setCreating(null)} />}
    </CommercialListPage>
  );
}
