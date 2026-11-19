import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Alert, Button, Flex } from "antd";
import { api, type OptionKind, type Query, type Schema } from "../api";
import { RemoteSelect } from "../RemoteSelect";
import { useMutation } from "../useResource";

type Defaults = { PA: string[]; QA: string[] };
type CopyProps = {
  projectId: number;
  pmId: number;
  actions: Schema["ProjectMemberAction"][];
  onCopy: (defaults: Defaults) => void;
  disabled?: boolean;
};

function SourcePicker({ projectId, pmId, actions, disabled, onCopy, onClose }: CopyProps & { onClose: () => void }) {
  const [sourceId, setSourceId] = useState<number>();
  const fieldId = useId();
  const mutation = useMutation();
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);
  const loadProjects = useCallback(async (_kind: OptionKind, query: Query, signal: AbortSignal) => {
    const page = await api.projects({ ...query, pm_id: pmId }, signal);
    return {
      count: page.count,
      items: page.items.filter(project => project.pm_id === pmId && project.project_id !== projectId)
        .map(project => ({ id: project.project_id, label: project.project_code + " · " + project.project_name })),
    };
  }, [pmId, projectId]);

  function copy() {
    if (!sourceId || sourceId === projectId || disabled) return;
    void mutation.run(() => {
      request.current = new AbortController();
      return api.projectMemberPermissions(sourceId, request.current.signal);
    }, source => {
      const defaultsFor = (role: keyof Defaults) => actions.filter(action => {
        if (action.key === "project_read") return true;
        const allowed = role === "PA" ? action.pa_allowed : action.qa_allowed && action.kind === "read";
        return allowed && action.delegable && source.defaults[role].includes(action.key);
      }).map(action => action.key);
      onCopy({ PA: defaultsFor("PA"), QA: defaultsFor("QA") });
      onClose();
    });
  }

  return <Flex vertical gap={4}>
    <Flex gap={8} align="center" wrap>
      <label htmlFor={fieldId}>来源项目</label>
      <div style={{ minWidth: 200 }}>
        <RemoteSelect id={fieldId} kind="parents" paginated loadOptions={loadProjects}
          disabled={disabled || mutation.pending} value={sourceId} onChange={setSourceId} />
      </div>
      <Button disabled={!sourceId || disabled} loading={mutation.pending} onClick={copy}>套用</Button>
      <Button onClick={onClose}>取消</Button>
    </Flex>
    {mutation.error && <Alert type="error" title={mutation.error.message} />}
  </Flex>;
}

export function DefaultPolicyCopy(props: CopyProps) {
  const [sourceFor, setSourceFor] = useState<string>();
  const target = props.pmId + "/" + props.projectId;
  return sourceFor === target && !props.disabled
    ? <SourcePicker key={target} {...props} onClose={() => setSourceFor(undefined)} />
    : <Button disabled={props.disabled || !props.pmId} onClick={() => setSourceFor(target)}>复制默认</Button>;
}
