import type { Project } from "../api";
import { ProjectPersonnel } from "./ProjectPersonnel";
import { ProjectPersonnelEditor } from "./ProjectPersonnelEditor";
import { ProjectMemberPermissions } from "./ProjectMemberPermissions";

export function ProjectPersonnelPanel({
  project,
  canConfigurePeople,
  navigate,
  onDenied,
  onChanged,
}: {
  project: Project;
  canConfigurePeople: boolean;
  navigate: (path: string) => void;
  onDenied: (error: Error) => void;
  onChanged: () => void;
}) {
  return (
    <ProjectPersonnel
      key={`${project.project_id}:${project.version}`}
      projectId={project.project_id}
      onDenied={onDenied}
      navigate={navigate}
      configuredActions={
        <div className="pd-personnel-actions">
          {canConfigurePeople && (
            <ProjectPersonnelEditor
              key={`editor:${project.project_id}:${project.version}`}
              project={project}
              onChanged={onChanged}
              onDenied={onDenied}
            />
          )}
          {project.can_manage_member_permissions && (
            <ProjectMemberPermissions
              key={project.project_id}
              projectId={project.project_id}
              pmId={project.pm_id}
            />
          )}
        </div>
      }
    />
  );
}
