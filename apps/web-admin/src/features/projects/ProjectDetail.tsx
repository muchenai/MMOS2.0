import { useCallback, useState } from "react";
import { Alert, Button, Descriptions, Divider, Space } from "antd";
import { ObjectDetailPage } from "@mmos/ui";
import { api } from "./api";
import { FieldDetails } from "./Fields";
import { progressFields, projectFields } from "./fieldDefinitions";
import { EnumTag } from "../../shared/presentation/EnumTag";
import { CodeValue } from "../../shared/presentation/DataValue";
import { ProjectHistory } from "./ProjectHistory";
import { ProjectLifecycle } from "./ProjectLifecycle";
import { ProjectSettlement } from "../settlement/ProjectSettlement";
import { ProjectAction, ProjectEdit } from "./ProjectForms";
import { ResourceState } from "./ResourceState";
import { useResource } from "./useResource";

export function ProjectDetail({
  id,
  manageAll,
  navigate,
}: {
  id: number;
  manageAll: boolean;
  navigate: (path: string) => void;
}) {
  const loader = useCallback(
    async (signal: AbortSignal) => {
      const [project, history] = await Promise.all([
        api.project(id, signal),
        api.history(id, signal),
      ]);
      return { project, history };
    },
    [id],
  );
  const state = useResource(loader);
  const [mode, setMode] = useState<"edit" | "reassign" | "void" | null>(null);
  const refresh = () => {
    setMode(null);
    state.reload();
  };
  if (!state.data)
    return <ResourceState error={state.error} reload={refresh} />;
  const { project, history } = state.data;
  return (
    <ObjectDetailPage
      title={project.project_name}
      description="项目资料与创建记录"
      actions={
        <Space wrap>
          <Button onClick={() => navigate("/projects")}>返回项目列表</Button>
          <Button onClick={refresh}>刷新项目</Button>
          {!mode && project.can_edit && (
            <Button onClick={() => setMode("edit")}>编辑项目</Button>
          )}
          {!mode && project.can_reassign && (
            <Button onClick={() => setMode("reassign")}>改派 PM</Button>
          )}
          {!mode && project.can_void && (
            <Button danger onClick={() => setMode("void")}>
              作废项目
            </Button>
          )}
        </Space>
      }
    >
      <Descriptions
        bordered
        column={{ xs: 1, sm: 2 }}
        items={[
          { key: "code", label: "项目编号", children: <CodeValue value={project.project_code} /> },
          {
            key: "status",
            label: "状态",
            children: <EnumTag domain="project" value={project.status} />,
          },
          { key: "customer", label: "客户", children: project.customer_name },
          {
            key: "requirement",
            label: "来源需求",
            children: project.requirement_name,
          },
          { key: "pm", label: "当前 PM", children: project.pm_name },
          {
            key: "parent",
            label: "父项目",
            children: project.parent
              ? `${project.parent.project_code} · ${project.parent.project_name}`
              : "—",
          },
        ]}
      />
      <Alert type="info" title="密级仅为资料标记，不代表额外的数据访问控制。" />
      <Divider titlePlacement="left">项目流转</Divider>
      <ProjectLifecycle key={`lifecycle-${project.version}`} projectId={id} onChanged={refresh} onDenied={state.deny} />
      <Divider titlePlacement="left">分期验收与回款进度</Divider>
      <ProjectSettlement key={`settlement-${project.version}`} projectId={id} navigate={navigate} onChanged={refresh} onDenied={state.deny} />
      <Divider titlePlacement="left">当前项目资料</Divider>
      {mode === "edit" ? (
        <ProjectEdit
          project={project}
          manageAll={manageAll}
          onSaved={refresh}
          onDenied={state.deny}
          onCancel={() => setMode(null)}
        />
      ) : (
        <FieldDetails
          fields={[...projectFields, ...progressFields]}
          values={project}
        />
      )}
      {(mode === "reassign" || mode === "void") && (
        <>
          <Divider titlePlacement="left">
            {mode === "reassign" ? "改派 PM" : "作废项目"}
          </Divider>
          <ProjectAction
            project={project}
            action={mode}
            onSaved={refresh}
            onDenied={state.deny}
            onCancel={() => setMode(null)}
          />
        </>
      )}
      <ProjectHistory history={history} />
    </ObjectDetailPage>
  );
}
