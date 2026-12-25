import { useCallback, useEffect, useRef, useState } from "react";
import { MaterialAttachmentCorrection, MaterialCorrection } from "./MaterialContactCorrection";
import { Alert, Button, Descriptions, Modal, Space, Spin, Tag, Typography } from "antd";
import { ResourceState } from "../projects/ResourceState";
import { useResource } from "../projects/useResource";
import { materialCheckLabels, materialMatchIssues } from "./materialMatchIssues";
import { hrApi } from "./api";

const attachmentLabels = { identity_file: "证件附件", education_file: "学历证明", bank_file: "银行卡附件（正反面）" };
const profileLabels = { contact: "联系资料", education: "学历与能力资料", personal: "本人及证件资料", bank: "银行资料" };

const fieldSections: Array<{ title: string; labels: string[] }> = [
  {
    title: "基本信息与证件",
    labels: [
      "姓名", "人员类别", "性别", "政治面貌", "民族", "籍贯",
      "是否有曾用名", "曾用名", "证件号码", "首次入境日期", "预计离境日期",
    ],
  },
  {
    title: "联系与紧急联系人",
    labels: [
      "当前联系电话", "当前联系地址", "紧急联系人", "紧急联系人关系", "紧急联系人电话",
    ],
  },
  {
    title: "学历与能力",
    labels: ["学历", "学校", "专业", "毕业年月", "英语水平", "简历补充", "能力标签"],
  },
  {
    title: "银行资料",
    labels: ["银行", "银行卡号", "开户行（其他银行请包含银行名称）", "开户行"],
  },
];

const booleanFlagLabels = new Set(["是否有曾用名"]);

type MaterialRevealKey = "identity_number" | "bank_account";

const LABEL_TO_REVEAL_KEY: Record<string, MaterialRevealKey> = {
  "证件号码": "identity_number",
  "银行卡号": "bank_account",
};

function isAbortError(error: unknown): boolean {
  return (
    (error instanceof DOMException && error.name === "AbortError")
    || (error instanceof Error && error.name === "AbortError")
  );
}

function isTruthyFlag(value: unknown): boolean | undefined {
  if (typeof value === "boolean") return value;
  if (value === 1 || value === "1") return true;
  if (value === 0 || value === "0") return false;
  return undefined;
}

function isFieldNotApplicable(label: string, fieldMap: Map<string, unknown>): boolean {
  if (label === "曾用名") {
    const hasPrev = fieldMap.get("是否有曾用名");
    return isTruthyFlag(hasPrev) === false || hasPrev === "没有" || hasPrev === "否";
  }
  if (label === "首次入境日期" || label === "预计离境日期") {
    const category = fieldMap.get("人员类别");
    return category === "中国大陆居民";
  }
  return false;
}

function maskSensitiveMaterialValue(label: string, value: unknown) {
  if (label !== "证件号码" && label !== "银行卡号") return value;
  const text = String(value ?? "").trim();
  if (!text) return value;
  if (text.length <= 4) return "*".repeat(text.length);
  if (/^\*{4,}/.test(text)) return text;
  return `****${text.slice(-4)}`;
}

function MaterialFieldValue({
  label,
  value,
  fieldMap,
  canRevealIdentity,
  canRevealBank,
  revealed,
  loadingKey,
  onReveal,
  onHide,
}: {
  label: string;
  value: unknown;
  fieldMap: Map<string, unknown>;
  canRevealIdentity: boolean;
  canRevealBank: boolean;
  revealed: Partial<Record<MaterialRevealKey, string>>;
  loadingKey: MaterialRevealKey | null;
  onReveal: (key: MaterialRevealKey) => void;
  onHide: (key: MaterialRevealKey) => void;
}) {
  const hasValue = value !== null && value !== undefined && value !== "";
  if (!hasValue && isFieldNotApplicable(label, fieldMap)) {
    return <Typography.Text type="secondary">无需填写</Typography.Text>;
  }
  const flag = typeof value === "boolean" || booleanFlagLabels.has(label) ? isTruthyFlag(value) : undefined;
  const revealKey = LABEL_TO_REVEAL_KEY[label];
  const canReveal = Boolean(
    hasValue
      && revealKey
      && ((revealKey === "identity_number" && canRevealIdentity)
        || (revealKey === "bank_account" && canRevealBank)),
  );
  const plain = canReveal && revealKey ? revealed[revealKey] : undefined;
  const masked = maskSensitiveMaterialValue(label, value);
  const display = flag !== undefined ? (flag ? "有" : "没有") : hasValue ? String(masked) : "—";
  return <Space size={6} wrap>
    {plain ? (
      <Typography.Text copyable={{ text: plain }}>{plain}</Typography.Text>
    ) : (
      <span>{display}</span>
    )}
    <Tag color={hasValue ? "green" : undefined} style={{ marginInlineEnd: 0 }}>
      {hasValue ? "已提供" : "待补齐"}
    </Tag>
    {canReveal && revealKey && (
      plain ? (
        <Button key="hide" type="link" size="small" autoInsertSpace={false} onClick={() => onHide(revealKey)}>
          隐藏
        </Button>
      ) : (
        <Button
          key="reveal"
          type="link"
          size="small"
          disabled={loadingKey === revealKey}
          onClick={() => onReveal(revealKey)}
        >
          {loadingKey === revealKey ? "加载中..." : "查看完整号码"}
        </Button>
      )
    )}
  </Space>;
}

function groupFields(fields: Array<{ label: string; value: unknown }>) {
  const matched = new Set<string>();
  const sections: Array<{ title: string; items: Array<{ label: string; value: unknown }> }> = [];
  for (const section of fieldSections) {
    const items = fields.filter(field => section.labels.includes(field.label));
    if (items.length) {
      items.forEach(item => matched.add(item.label));
      sections.push({ title: section.title, items });
    }
  }
  const remaining = fields.filter(field => !matched.has(field.label));
  if (remaining.length) {
    sections.push({ title: sections.length ? "其他资料" : "提交资料", items: remaining });
  }
  return sections;
}

type MaterialRevealState = {
  intakeId: number;
  fields: Partial<Record<MaterialRevealKey, string>>;
  loadingKey: MaterialRevealKey | null;
  error: string | null;
};

export function SubmittedMaterialDialog({ intakeId, close, onSaved }: {
  intakeId: number; close: () => void; onSaved?: () => void;
}) {
  const [saved, setSaved] = useState<string>();
  const [revealState, setRevealState] = useState<MaterialRevealState>({
    intakeId,
    fields: {},
    loadingKey: null,
    error: null,
  });
  const revealAbortRef = useRef<AbortController | null>(null);
  const revealSeqRef = useRef(0);

  const load = useCallback((signal: AbortSignal) => hrApi.submittedOnboardingMaterial(intakeId, signal), [intakeId]);
  const state = useResource(load, { refreshOnPermissionsChanged: true });
  const canRevealIdentity = Boolean(state.data?.can_reveal_identity);
  const canRevealBank = Boolean(state.data?.can_reveal_bank);
  const revealScopeKey = `${intakeId}:${canRevealIdentity ? 1 : 0}:${canRevealBank ? 1 : 0}`;
  const [prevRevealScopeKey, setPrevRevealScopeKey] = useState(revealScopeKey);

  if (prevRevealScopeKey !== revealScopeKey) {
    setPrevRevealScopeKey(revealScopeKey);
    setRevealState({ intakeId, fields: {}, loadingKey: null, error: null });
  }

  useEffect(() => {
    revealAbortRef.current?.abort();
    revealAbortRef.current = null;
    revealSeqRef.current += 1;
    return () => {
      revealAbortRef.current?.abort();
      revealAbortRef.current = null;
      revealSeqRef.current += 1;
    };
  }, [revealScopeKey]);

  const activeReveal = revealState.intakeId === intakeId
    ? revealState
    : { intakeId, fields: {}, loadingKey: null, error: null };

  const abortAndClearReveal = () => {
    revealAbortRef.current?.abort();
    revealAbortRef.current = null;
    revealSeqRef.current += 1;
    setRevealState({ intakeId, fields: {}, loadingKey: null, error: null });
  };

  const savedCategory = (label: string) => {
    setSaved(label);
    abortAndClearReveal();
    state.reload();
    onSaved?.();
  };
  const reload = () => {
    setSaved(undefined);
    abortAndClearReveal();
    state.reload();
  };

  const handleClose = () => {
    abortAndClearReveal();
    close();
  };

  const handleReveal = async (key: MaterialRevealKey) => {
    const targetIntakeId = intakeId;
    revealAbortRef.current?.abort();
    const controller = new AbortController();
    revealAbortRef.current = controller;
    const seq = revealSeqRef.current + 1;
    revealSeqRef.current = seq;
    setRevealState(prev => ({
      intakeId: targetIntakeId,
      fields: prev.intakeId === targetIntakeId ? prev.fields : {},
      loadingKey: key,
      error: null,
    }));
    try {
      const data = await hrApi.revealOnboardingMaterialSensitive(targetIntakeId, controller.signal);
      if (controller.signal.aborted || revealSeqRef.current !== seq) return;
      const plain = typeof data?.[key] === "string" ? data[key].trim() : "";
      if (!plain) {
        setRevealState(prev => ({
          intakeId: targetIntakeId,
          fields: prev.intakeId === targetIntakeId ? prev.fields : {},
          loadingKey: null,
          error: "当前暂无可展示的完整号码",
        }));
        return;
      }
      setRevealState(prev => ({
        intakeId: targetIntakeId,
        fields: { ...(prev.intakeId === targetIntakeId ? prev.fields : {}), [key]: plain },
        loadingKey: null,
        error: null,
      }));
    } catch (error) {
      if (controller.signal.aborted || revealSeqRef.current !== seq || isAbortError(error)) return;
      const message = error instanceof Error && error.message ? error.message : "无权查看完整号码或读取失败";
      setRevealState(prev => ({
        intakeId: targetIntakeId,
        fields: prev.intakeId === targetIntakeId ? prev.fields : {},
        loadingKey: null,
        error: message,
      }));
    } finally {
      if (revealSeqRef.current === seq) {
        if (revealAbortRef.current === controller) revealAbortRef.current = null;
        setRevealState(prev =>
          prev.intakeId === targetIntakeId && prev.loadingKey === key
            ? { ...prev, loadingKey: null }
            : prev,
        );
      }
    }
  };

  const handleHide = (key: MaterialRevealKey) => {
    setRevealState(prev => {
      if (prev.intakeId !== intakeId) return { intakeId, fields: {}, loadingKey: null, error: null };
      const next = { ...prev.fields };
      delete next[key];
      return { ...prev, fields: next, error: null };
    });
  };

  const fieldMap = new Map((state.data?.fields ?? []).map(field => [field.label, field.value]));
  const sections = state.data ? groupFields(state.data.fields) : [];

  return <Modal
    open
    centered
    title="入职资料"
    onCancel={handleClose}
    footer={null}
    width={840}
    styles={{ body: { maxHeight: "calc(100vh - 200px)", overflowY: "auto", paddingRight: 8, paddingBottom: 16 } }}
  >
    {state.error ? <ResourceState error={state.error} reload={state.reload} /> : !state.data ? <Spin /> : (
      <Space orientation="vertical" size="middle" style={{ width: "100%" }}>
        {state.data.has_registered_binding && state.data.match_issue && <Alert type="warning" showIcon
          title="已保留原建档关联。如需更正，请按人事信息变更流程处理。" />}
        {saved && <Alert type="success" showIcon title={saved + "已更正"} />}
        {activeReveal.error && (
          <Alert
            type="error"
            showIcon
            closable
            onClose={() => setRevealState(prev => (prev.intakeId === intakeId ? { ...prev, error: null } : prev))}
            title="无法查看完整号码"
            description={activeReveal.error}
          />
        )}

        <Descriptions bordered column={{ xs: 1, sm: 2 }} size="small" title="关联与核验状态"
          styles={{ label: { whiteSpace: "nowrap", minWidth: 120 } }}
          items={[
          { key: "recruitment", label: "招聘编号", children: state.data.recruitment_number || "待核对" },
          {
            key: "match",
            label: "匹配状态",
            children:
              ({
                MATCHED: "已关联",
                PENDING: "待关联",
                REVIEW: "关联异常",
                已关联: "已关联",
                已匹配: "已关联",
                待关联: "待关联",
                待匹配: "待关联",
                关联异常: "关联异常",
                待核对: "关联异常",
              } as Record<string, string>)[state.data.match_status] ?? "待核对",
          },
          ...(state.data.material_check ? [{
            key: "completeness",
            label: "本人资料",
            children: (
              <Tag color={state.data.material_check.state === "COMPLETE" ? "green" : "orange"} style={{ marginInlineEnd: 0 }}>
                {materialCheckLabels[state.data.material_check.state]}
              </Tag>
            ),
          }] : []),
          ...(state.data.material_check?.missing_fields?.length ? [{
            key: "missing", label: "本人须补齐", span: 2,
            children: state.data.material_check.missing_fields.join("、"),
          }] : []),
          ...(state.data.match_issue ? [{
            key: "match-issue", label: "关联异常", span: 2,
            children: materialMatchIssues[state.data.match_issue] ?? "请核对招聘来源",
          }] : []),
        ]} />

        {sections.map(section => (
          <Descriptions
            key={section.title}
            bordered
            size="small"
            title={section.title}
            column={{ xs: 1, sm: 2 }}
            styles={{ label: { whiteSpace: "nowrap", minWidth: 136 } }}
            items={section.items.map(({ label, value }) => ({
              key: label,
              label,
              span: label.includes("地址") || label.includes("开户行") ? 2 : 1,
              children: (
                <MaterialFieldValue
                  label={label}
                  value={value}
                  fieldMap={fieldMap}
                  canRevealIdentity={canRevealIdentity}
                  canRevealBank={canRevealBank}
                  revealed={activeReveal.fields}
                  loadingKey={activeReveal.loadingKey}
                  onReveal={key => { void handleReveal(key); }}
                  onHide={handleHide}
                />
              ),
            }))}
          />
        ))}

        {state.data.attachments.length > 0 && (
          <div>
            <Typography.Text strong style={{ display: "block", marginBottom: 8 }}>已上传附件</Typography.Text>
            <Space wrap>
              {state.data.attachments.map(field => (
                <Button
                  key={field}
                  target="_blank"
                  rel="noopener noreferrer"
                  href={"/api/v1/hr/onboarding-materials/" + intakeId + "/attachments/" + field + "/"}
                >
                  {attachmentLabels[field]}
                </Button>
              ))}
            </Space>
          </div>
        )}

        {(() => {
          const shownReasons = new Set<string>();
          return (["contact", "education", "personal", "bank"] as const).map(category => {
            const access = state.data?.[`${category}_correction`];
            if (!access) return null;
            const reason = access.blocked_reason?.trim();
            const hideBlockedReason = Boolean(reason && shownReasons.has(reason));
            if (reason) shownReasons.add(reason);
            return <MaterialCorrection key={category + "-" + intakeId + "-" + access.version}
              category={category} intakeId={intakeId} access={access} deny={state.deny}
              hideBlockedReason={hideBlockedReason}
              reload={reload} onSaved={() => savedCategory(profileLabels[category])} />;
          });
        })()}
        {state.data.attachment_correction?.fields.map(field => <MaterialAttachmentCorrection
          key={field.key + "-" + field.version} intakeId={intakeId} field={field}
          blockedReason={state.data?.attachment_correction?.blocked_reason ?? ""}
          deny={state.deny} reload={reload} onSaved={() => savedCategory(attachmentLabels[field.key])} />)}
      </Space>
    )}
  </Modal>;
}
