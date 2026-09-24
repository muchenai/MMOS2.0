import { ObjectDetailPage, PageState } from "@enterprise-erp/ui";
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
import { ApplicationDetailPage } from "../applications/ApplicationDetailPage";
import { ApplicationListPage } from "../applications/ApplicationListPage";
import { TodoPage } from "../todos/TodoPage";
import { TrialDetailPage } from "../trials/TrialDetailPage";
import { TrialListPage } from "../trials/TrialListPage";

export default function BusinessPages({
  path,
  capabilities,
  navigate,
}: {
  path: string;
  capabilities: Capabilities;
  navigate: (path: string) => void;
}) {
  if (path === "/people" && capabilities.manage_people)
    return <MasterDataPage key="people" kind="people" />;
  if (path === "/customers" && capabilities.manage_customers)
    return <MasterDataPage key="customers" kind="customers" />;
  if (path === "/person-links" && capabilities.manage_person_links)
    return <PersonLinksPage capabilities={capabilities} />;
  if (path === "/requirements" && capabilities.manage_all_projects)
    return <RequirementsList navigate={navigate} />;
  if (path === "/available-requirements" && capabilities.can_view_projects)
    return (
      <RequirementsList
        navigate={navigate}
        readOnly
        availableOnly
        canClaim={capabilities.person_id != null}
        title="可承接需求"
      />
    );
  if (path === "/todos" && capabilities.can_view_projects)
    return (
      <TodoPage
        manageAll={capabilities.manage_all_projects}
        navigate={navigate}
      />
    );
  if (path === "/trials" && capabilities.can_view_projects)
    return (
      <TrialListPage
        manageAll={capabilities.manage_all_projects}
        navigate={navigate}
      />
    );
  if (path === "/applications" && capabilities.can_view_projects)
    return (
      <ApplicationListPage
        manageAll={capabilities.manage_all_projects}
        navigate={navigate}
      />
    );
  const application = /^\/applications\/(\d+)$/.exec(path);
  if (application && capabilities.can_view_projects)
    return (
      <ApplicationDetailPage
        key={path}
        id={Number(application[1])}
        manageAll={capabilities.manage_all_projects}
        navigate={navigate}
      />
    );
  if (path === "/requirements/new" && capabilities.manage_all_projects)
    return <RequirementCreate navigate={navigate} />;
  const requirement = /^\/requirements\/(\d+)$/.exec(path);
  if (requirement && capabilities.manage_all_projects)
    return (
      <RequirementDetail
        key={path}
        id={Number(requirement[1])}
        navigate={navigate}
      />
    );
  if (path === "/projects" && capabilities.can_view_projects)
    return (
      <ProjectList
        manageAll={capabilities.manage_all_projects}
        navigate={navigate}
      />
    );
  if (path === "/projects/new" && capabilities.manage_all_projects)
    return (
      <ObjectDetailPage
        title="创建子项目"
        actions={
          <Button onClick={() => navigate("/projects")}>返回项目列表</Button>
        }
      >
        <ProjectCreate
          onCreated={(project) => navigate(`/projects/${project.project_id}`)}
        />
      </ObjectDetailPage>
    );
  const trial = /^\/projects\/(\d+)\/trial$/.exec(path);
  if (trial && capabilities.can_view_projects)
    return (
      <TrialDetailPage
        key={path}
        projectId={Number(trial[1])}
        canEdit={capabilities.can_edit_projects}
        manageAll={capabilities.manage_all_projects}
        navigate={navigate}
      />
    );
  const match = /^\/projects\/(\d+)$/.exec(path);
  if (match && capabilities.can_view_projects)
    return (
      <ProjectDetail
        key={path}
        id={Number(match[1])}
        manageAll={capabilities.manage_all_projects}
        navigate={navigate}
      />
    );
  return <PageState state="forbidden" />;
}
