export function pendingApproval<T extends { id: number; title: string; created_at: string }>(approval: T) {
  return {
    key: `APPROVAL:${approval.id}`, kind: 'APPROVAL', title: approval.title,
    created_at: approval.created_at, target_url: `/todos/${approval.id}`,
    project_name: '', person_name: '', approval,
  };
}
