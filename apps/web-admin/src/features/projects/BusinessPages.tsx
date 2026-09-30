import { ObjectDetailPage, PageState } from "@mmos/ui";
import { Button } from "antd";
import type { Capabilities } from "./api";
import { ProjectList } from "./ProjectList";
import { ProjectDetail } from "./ProjectDetail";
import { ProjectCreate } from "./ProjectForms";
import { MasterDataPage } from "./MasterDataPage";
import { PersonLinksPage } from "./PersonLinksPage";
import {
  RequirementCreate,
  RequirementDetail,
  RequirementsList,
} from "./RequirementsPage";
import { ApplicationDetail } from "./ApplicationDetail";
import { ApplicationList } from "./ApplicationList";
import { TrialDetail, TrialsList } from "./TrialsPage";
import { AcceptancePage } from "../settlement/AcceptancePage";
import { InvoiceLedger, ReceiptLedger } from "../settlement/FinanceLedgers";
import { OrganizationPage } from "./OrganizationPage";
import { DirectorySyncPage } from "./DirectorySyncPage";
import { projectStages } from "./projectStages";

export default function BusinessPages({
  path,
  capabilities,
  navigate,
  userId,
}: {
  path: string;
  capabilities: Capabilities;
  navigate: (path: string) => void;
  userId: number;
}) {
  if (path === "/people" && capabilities.manage_people)
    return <MasterDataPage key="people" kind="people" manageAssignments={capabilities.manage_assignments} manageDirectorySync={capabilities.manage_directory_sync} />;
  if (path === "/organization" && capabilities.manage_organization) return <OrganizationPage />;
  if (path === "/directory-sync" && capabilities.manage_directory_sync) return <DirectorySyncPage navigate={navigate} />;
  if (path === "/customers" && capabilities.manage_customers)
    return <MasterDataPage key="customers" kind="customers" />;
  if (path === "/person-links" && capabilities.manage_person_links)
    return <PersonLinksPage capabilities={capabilities} />;
  if (path === "/requirements" && (capabilities.manage_all_projects || capabilities.can_view_projects))
    return (
      <RequirementsList
        navigate={navigate}
        readOnly={!capabilities.manage_all_projects}
        title="需求列表"
      />
    );
  if (path === "/applications" && capabilities.can_view_projects)
    return <ApplicationList navigate={navigate} canClaim={Boolean(capabilities.person_id)} />;
  if (path === "/trials" && capabilities.can_view_projects)
    return <TrialsList navigate={navigate} />;
  if (capabilities.can_view_projects) {
    if (path === "/quotations") return <ProjectList canViewFinance={Boolean(capabilities.can_view_settlement)} manageAll={false} quoting navigate={navigate} userId={userId} />;
    if (path === "/acceptances") return <AcceptancePage navigate={navigate} canCreate={capabilities.can_edit_projects || capabilities.manage_all_projects} />;
    if (path === "/invoices" && capabilities.can_view_settlement) return <InvoiceLedger canManage={Boolean(capabilities.can_manage_settlement)} />;
    if (path === "/receipts" && capabilities.can_view_settlement) return <ReceiptLedger canRecord={Boolean(capabilities.can_record_receipt)} />;
  }
  const trial = /^\/trials\/(\d+)$/.exec(path);
  if (trial && capabilities.can_view_projects)
    return <TrialDetail key={path} id={Number(trial[1])} navigate={navigate} />;
  const application = /^\/applications\/(\d+)$/.exec(path);
  if (application && capabilities.can_view_projects)
    return <ApplicationDetail key={path} id={Number(application[1])} navigate={navigate} />;
  if (path === "/requirements/new" && capabilities.manage_all_projects)
    return <RequirementCreate navigate={navigate} />;
  const requirement = /^\/requirements\/(\d+)$/.exec(path);
  if (requirement && (capabilities.manage_all_projects || capabilities.can_view_projects))
    return (
      <RequirementDetail
        key={path}
        id={Number(requirement[1])}
        navigate={navigate}
        readOnly={!capabilities.manage_all_projects}
        canClaim={Boolean(capabilities.person_id)}
      />
    );
  if (path === "/projects" && capabilities.can_view_projects)
    return (
      <ProjectList
        manageAll={Boolean(capabilities.can_direct_create_project)}
        canViewFinance={Boolean(capabilities.can_view_settlement)}
        navigate={navigate}
        userId={userId}
      />
    );
  if (path === "/projects/new" && capabilities.can_direct_create_project)
    return (
      <ObjectDetailPage
        title="创建项目"
        actions={
          <Button onClick={() => navigate("/projects")}>返回项目列表</Button>
        }
      >
        <ProjectCreate
          onCreated={(project) => navigate(`/projects/${project.project_id}`)}
        />
      </ObjectDetailPage>
    );
  const stageMatch = /^\/projects\/(\d+)\/stages\/([a-z]+)$/.exec(path);
  const stage = projectStages.find((item) => item.key === stageMatch?.[2]);
  if (stageMatch && stage && capabilities.can_view_projects)
    return <ProjectDetail key={path} id={Number(stageMatch[1])} section="stages" stageKey={stage.key} manageAll={capabilities.manage_all_projects} capabilities={capabilities} navigate={navigate} />;
  const match = /^\/projects\/(\d+)(?:\/(stages|acceptances|finance|history))?$/.exec(path);
  if (match && capabilities.can_view_projects)
    return (
      <ProjectDetail
        key={path}
        id={Number(match[1])}
        section={(match[2] as "stages" | "acceptances" | "finance" | "history") || "overview"}
        capabilities={capabilities}
        manageAll={capabilities.manage_all_projects}
        navigate={navigate}
      />
    );
  return <PageState state="forbidden" />;
}
