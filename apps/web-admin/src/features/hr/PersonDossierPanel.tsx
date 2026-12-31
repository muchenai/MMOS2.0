import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Descriptions, Space, Tag, Typography } from 'antd';
import type { Schema } from '../projects/api';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { spaLinkProps } from '../../shared/navigation/spaLink';
import { hrApi } from './api';
import { PersonnelAttachmentLink } from './PersonnelAttachmentLink';
import { personnelSourceAttachments, personnelSourceValue } from './personnelSourceValues';

const personal = [
  ['gender', '性别', '性别'], ['ethnicity', '民族', '民族'], ['political_status', '政治面貌', '政治面貌'], ['birthday', '生日', '生日'],
  ['native_place', '籍贯', '籍贯'], ['has_previous_name', '是否有曾用名', '是否存在曾用名'], ['previous_name', '曾用名', '曾用名'],
  ['phone', '联系电话', '联系电话'], ['address', '联系地址', '联系地址'],
] as const;
const emergency = [
  ['emergency_name', '紧急联系人', '紧急联系人'], ['emergency_relationship', '紧急联系人关系', '紧急联系人关系'],
  ['emergency_phone', '紧急联系人电话', '紧急联系人电话号码'],
] as const;
const identityExtraFields: readonly [Exclude<RevealableIdentityField, 'identity_number'>, string, readonly string[]][] = [
  ['identity_card_number', '身份证号', ['身份证号']],
  ['return_permit_number', '回乡证', ['港澳通行证', '回乡证']],
  ['taiwan_permit_number', '台胞证', ['台胞证']],
  ['passport_number', '护照号', ['护照号']],
];
const education = [
  ['education', '学历', '学历'], ['school', '学校', '学校'], ['institution_tier', '院校等级', '院校等级'],
  ['major', '专业', '专业'], ['major_type', '专业类型', '专业类型'], ['graduation', '毕业年月', '毕业年月'],
  ['special_plan', '特殊计划', ''],
] as const;
const resume = [['resume_supplement', '简历补充', '简历补充']] as const;
const ability = [['english', '英语水平', '英语水平'], ['ability_tags', '能力标签', '能力标签']] as const;

type RevealableIdentityField =
  | 'identity_number'
  | 'identity_card_number'
  | 'return_permit_number'
  | 'taiwan_permit_number'
  | 'passport_number';

const REVEALABLE_IDENTITY_FIELDS = new Set<RevealableIdentityField>([
  'identity_number',
  'identity_card_number',
  'return_permit_number',
  'taiwan_permit_number',
  'passport_number',
]);

function isRevealableIdentityField(key: string): key is RevealableIdentityField {
  return REVEALABLE_IDENTITY_FIELDS.has(key as RevealableIdentityField);
}

function hasFieldValue(value: unknown): boolean {
  if (value === null || value === undefined) return false;
  if (typeof value === 'string') return value.trim() !== '';
  return true;
}

function normalizeIdentityType(raw: unknown): string {
  if (typeof raw !== 'string') return '';
  const cleaned = raw.trim();
  if (!cleaned) return '';
  if (cleaned.includes('港澳') || cleaned.includes('回乡证')) return '回乡证';
  if (cleaned.includes('台湾') || cleaned.includes('台胞')) return '台胞证';
  if (cleaned.includes('护照') || cleaned.includes('外籍')) return '护照';
  if (cleaned.includes('居民身份证') || cleaned.includes('大陆') || cleaned === '身份证') {
    return '身份证';
  }
  return cleaned;
}

function pickSourceField(
  source: Schema['PersonFeishuSource'] | null | undefined,
  canReadSource: boolean,
  names: readonly string[],
): unknown {
  if (!canReadSource) return undefined;
  for (const name of names) {
    const val = personnelSourceValue(source, name);
    if (hasFieldValue(val)) return val;
  }
  return undefined;
}

function isAbortError(error: unknown): boolean {
  return (
    (error instanceof DOMException && error.name === 'AbortError')
    || (error instanceof Error && error.name === 'AbortError')
  );
}

type RevealState = {
  scopeKey: string;
  fields: Partial<Record<RevealableIdentityField, string>>;
  loadingField: RevealableIdentityField | null;
  error: string | null;
};

const EMPTY_REVEAL_STATE: RevealState = {
  scopeKey: '',
  fields: {},
  loadingField: null,
  error: null,
};

export function PersonDossierPanel({
  personId,
  active = true,
  dossier,
  source,
  canViewSensitive = true,
  canViewAttachments = true,
  navigate,
}: {
  personId?: number;
  active?: boolean;
  dossier: Schema['PersonDossier'];
  source?: Schema['PersonFeishuSource'] | null;
  canViewSensitive?: boolean;
  canViewAttachments?: boolean;
  navigate?: (path: string) => void;
}) {
  const scopeKey = active && canViewSensitive && personId != null ? String(personId) : '';
  const [prevScopeKey, setPrevScopeKey] = useState(scopeKey);
  const [revealState, setRevealState] = useState<RevealState>(EMPTY_REVEAL_STATE);
  const abortRef = useRef<AbortController | null>(null);
  const requestSeqRef = useRef(0);

  if (prevScopeKey !== scopeKey) {
    setPrevScopeKey(scopeKey);
    setRevealState(EMPTY_REVEAL_STATE);
  }

  const activeReveal = revealState.scopeKey === scopeKey ? revealState : EMPTY_REVEAL_STATE;
  const revealedFields = activeReveal.fields;
  const loadingField = activeReveal.loadingField;
  const revealError = activeReveal.error;

  useEffect(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    requestSeqRef.current += 1;
    return () => {
      abortRef.current?.abort();
      abortRef.current = null;
      requestSeqRef.current += 1;
    };
  }, [scopeKey]);

  const handleRevealField = async (field: RevealableIdentityField) => {
    if (!scopeKey || personId == null) return;
    const currentScope = scopeKey;
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    const seq = requestSeqRef.current + 1;
    requestSeqRef.current = seq;
    setRevealState(prev => ({
      scopeKey: currentScope,
      fields: prev.scopeKey === currentScope ? prev.fields : {},
      loadingField: field,
      error: null,
    }));
    try {
      const data = await hrApi.revealPersonSensitiveDossier(personId, controller.signal);
      if (controller.signal.aborted || requestSeqRef.current !== seq) return;
      const plain = typeof data?.[field] === 'string' ? data[field].trim() : '';
      if (!plain) {
        setRevealState(prev => ({
          scopeKey: currentScope,
          fields: prev.scopeKey === currentScope ? prev.fields : {},
          loadingField: null,
          error: '当前暂无可展示的完整证件号码',
        }));
        return;
      }
      setRevealState(prev => ({
        scopeKey: currentScope,
        fields: { ...(prev.scopeKey === currentScope ? prev.fields : {}), [field]: plain },
        loadingField: null,
        error: null,
      }));
    } catch (error) {
      if (controller.signal.aborted || requestSeqRef.current !== seq || isAbortError(error)) return;
      const message =
        error instanceof Error && error.message ? error.message : '无权查看完整证件号码或读取失败';
      setRevealState(prev => ({
        scopeKey: currentScope,
        fields: prev.scopeKey === currentScope ? prev.fields : {},
        loadingField: null,
        error: message,
      }));
    } finally {
      if (requestSeqRef.current === seq) {
        if (abortRef.current === controller) abortRef.current = null;
        setRevealState(prev =>
          prev.scopeKey === currentScope && prev.loadingField === field
            ? { ...prev, loadingField: null }
            : prev,
        );
      }
    }
  };

  const handleHideField = (field: RevealableIdentityField) => {
    setRevealState(prev => {
      if (prev.scopeKey !== scopeKey) return EMPTY_REVEAL_STATE;
      const nextFields = { ...prev.fields };
      delete nextFields[field];
      return { ...prev, fields: nextFields, error: null };
    });
  };

  const clearRevealError = () => {
    setRevealState(prev => (prev.scopeKey === scopeKey ? { ...prev, error: null } : prev));
  };

  const canReadSource = source?.state === 'AVAILABLE' || source?.state === 'STALE';
  if (dossier.state === 'NOT_CONNECTED' && !canReadSource) {
    return <Alert type="info" showIcon title="人员档案来源待接入"
      description="该人员暂无核验通过的入职资料关联。请先到入职资料表核对招聘编号和资料来源。"
      action={<Button type="link" {...spaLinkProps('/hr/onboarding-materials', navigate)}>去入职资料表核对来源</Button>} />;
  }
  const values = dossier.values;
  if ((dossier.state === 'NEEDS_REVIEW' || !values) && !canReadSource) {
    return <Alert type="warning" showIcon title="入职资料关联待核对"
      description="建档回执与入职资料关联未能核对，请到入职资料表查验原入职清单。"
      action={<Button type="link" {...spaLinkProps('/hr/onboarding-materials', navigate)}>去入职资料表处理</Button>} />;
  }
  const display = (key: string, value: unknown): string => {
    if (value === null || value === undefined || value === '') return '暂无资料';
    if (key.endsWith('_number') && typeof value === 'string' && value.length > 4) return `${'*'.repeat(value.length - 4)}${value.slice(-4)}`;
    return typeof value === 'boolean' ? (value ? '是' : '否') : String(value);
  };
  const attachmentLabels: Record<string, string> = {
    identity_file: '证件附件',
    education_file: '学历证明附件',
    bank_file: '银行卡附件',
  };
  const attachmentFields = dossier.attachment_fields ?? [];
  const historicalAttachments: Record<string, Schema['PersonSourceAttachmentView'][]> = {
    '教育资料': [
      ...(dossier.approval_attachments ?? []),
      ...personnelSourceAttachments(source, '学信网报告（在校生）/毕业证、学位证（毕业生）'),
    ],
    '履历资料': personnelSourceAttachments(source, '简历汇总'),
    '证件资料': canViewSensitive ? personnelSourceAttachments(source, '身份证正反面pdf文件') : [],
  };
  const fieldContent = (key: string, value: unknown) => {
    const hasValue = value !== null && value !== undefined && value !== '';
    const revealable = canViewSensitive && personId != null && hasValue && isRevealableIdentityField(key);
    const revealedValue = revealable ? revealedFields[key] : undefined;
    return <Space size={6} wrap>
      {hasValue ? (
        revealedValue ? (
          <Typography.Text copyable={{ text: revealedValue }}>{revealedValue}</Typography.Text>
        ) : (
          <span>{display(key, value)}</span>
        )
      ) : (
        <Typography.Text type="secondary">—</Typography.Text>
      )}
      <Tag color={hasValue ? 'green' : undefined}>{hasValue ? '已提供' : '暂无资料'}</Tag>
      {revealable && (
        revealedValue ? (
          <Button key="hide" type="link" size="small" autoInsertSpace={false} onClick={() => handleHideField(key)}>隐藏</Button>
        ) : (
          <Button
            key="reveal"
            type="link"
            size="small"
            disabled={loadingField === key}
            onClick={() => void handleRevealField(key)}
          >
            {loadingField === key ? '加载中...' : '查看完整号码'}
          </Button>
        )
      )}
    </Space>;
  };
  const localValues = (values as Record<string, unknown> | null | undefined) ?? undefined;
  const readDossierField = (key: string, sourceNames: readonly string[]): unknown => {
    const local = localValues?.[key];
    if (hasFieldValue(local)) return local;
    return pickSourceField(source, canReadSource, sourceNames);
  };

  const identityEntries: { key: string; fieldKey: string; label: string; value: unknown }[] = [];
  if (canViewSensitive) {
    const rawIdentityType = readDossierField('identity_type', ['人员（证照）类别', '证件类别', '证照类别']);
    const idValues: Record<RevealableIdentityField, unknown> = {
      identity_number: localValues?.identity_number,
      identity_card_number: readDossierField('identity_card_number', ['身份证号']),
      return_permit_number: readDossierField('return_permit_number', ['港澳通行证', '回乡证']),
      taiwan_permit_number: readDossierField('taiwan_permit_number', ['台胞证']),
      passport_number: readDossierField('passport_number', ['护照号']),
    };

    let identityType = normalizeIdentityType(rawIdentityType);
    if (!identityType) {
      if (hasFieldValue(idValues.identity_card_number)) identityType = '身份证';
      else if (hasFieldValue(idValues.return_permit_number)) identityType = '回乡证';
      else if (hasFieldValue(idValues.taiwan_permit_number)) identityType = '台胞证';
      else if (hasFieldValue(idValues.passport_number)) identityType = '护照';
    }

    const preferredByType: Partial<Record<string, RevealableIdentityField>> = {
      身份证: 'identity_card_number',
      回乡证: 'return_permit_number',
      台胞证: 'taiwan_permit_number',
      护照: 'passport_number',
    };
    const preferred = preferredByType[identityType];
    let primaryKey: RevealableIdentityField = 'identity_number';
    let primaryValue: unknown;
    if (preferred) {
      if (hasFieldValue(idValues[preferred])) {
        primaryKey = preferred;
        primaryValue = idValues[preferred];
      } else if (hasFieldValue(idValues.identity_number)) {
        primaryKey = 'identity_number';
        primaryValue = idValues.identity_number;
      } else {
        primaryKey = preferred;
        primaryValue = undefined;
      }
    } else {
      const fallbackOrder: readonly RevealableIdentityField[] = [
        'identity_number',
        'identity_card_number',
        'return_permit_number',
        'taiwan_permit_number',
        'passport_number',
      ];
      for (const candidate of fallbackOrder) {
        if (hasFieldValue(idValues[candidate])) {
          primaryKey = candidate;
          primaryValue = idValues[candidate];
          break;
        }
      }
    }

    identityEntries.push(
      { key: 'identity_type', fieldKey: 'identity_type', label: '证件类别', value: identityType || undefined },
      { key: `primary:${primaryKey}`, fieldKey: primaryKey, label: '证件号码', value: primaryValue },
    );

    for (const [extraKey, extraLabel] of identityExtraFields) {
      if (extraKey === primaryKey) continue;
      if (hasFieldValue(idValues[extraKey])) {
        identityEntries.push({
          key: extraKey,
          fieldKey: extraKey,
          label: extraLabel,
          value: idValues[extraKey],
        });
      }
    }

    const enteredOn = readDossierField('entered_on', ['首次入境时间']);
    const leavesOn = readDossierField('leaves_on', ['预计离境时间']);
    const isNonMainland = Boolean(identityType) && identityType !== '身份证';
    if (isNonMainland || hasFieldValue(enteredOn) || hasFieldValue(leavesOn)) {
      identityEntries.push(
        { key: 'entered_on', fieldKey: 'entered_on', label: '首次入境时间', value: enteredOn },
        { key: 'leaves_on', fieldKey: 'leaves_on', label: '预计离境时间', value: leavesOn },
      );
    }
  }

  return <div className="person-dossier">
    <Space className="person-dossier__source" size={8} wrap>
      {dossier.submitted_at && <><Typography.Text type="secondary">来源为已核验的入职资料，提交时间 {formatDateTime(dossier.submitted_at)}</Typography.Text>
        <Tag color="green">来源已核验</Tag></>}
      {dossier.approved_info_at && <Typography.Text type="secondary">飞书个人信息审批最近更新 {formatDateTime(dossier.approved_info_at)}</Typography.Text>}
      {dossier.approved_info_review_required && <Tag color="orange">审批状态已变化，沿用最近可信资料，待核对</Tag>}
      {canReadSource && <Typography.Text type="secondary">飞书人员主库最近成功读取 {formatDateTime(source.last_success_at)}</Typography.Text>}
      {source?.state === 'STALE' && <Tag color="orange">沿用最近成功的飞书资料</Tag>}
    </Space>
    {revealError && (
      <Alert
        type="error"
        showIcon
        closable
        onClose={clearRevealError}
        title="无法查看完整证件号码"
        description={revealError}
        style={{ marginBottom: 12 }}
      />
    )}
    <div className="person-dossier__grid">{[
      { title: '个人资料', fields: personal },
      { title: '紧急联系', fields: emergency },
      ...(canViewSensitive ? [{ title: '证件资料', fields: null }] : []),
      { title: '教育资料', fields: education },
      { title: '履历资料', fields: resume },
      { title: '能力资料', fields: ability },
    ].map(({ title, fields }) => <section className="person-dossier__section" key={title}><Descriptions title={title}
      column={{ xs: 1, sm: 2, lg: 3 }} layout="horizontal"
      items={fields
        ? fields.map(([key, label, sourceName]) => {
            const local = localValues?.[key];
            const historical = sourceName && canReadSource ? personnelSourceValue(source, sourceName) : undefined;
            return { key, label, children: fieldContent(key, local ?? historical) };
          })
        : identityEntries.map(entry => ({
            key: entry.key,
            label: entry.label,
            children: fieldContent(entry.fieldKey, entry.value),
          }))} />
      {canViewAttachments && !!historicalAttachments[title]?.length && <Space wrap>
        {historicalAttachments[title].map(file => <PersonnelAttachmentLink key={file.download_url} file={file} />)}
      </Space>}
    </section>)}</div>
    {!canViewSensitive && <Alert type="info" showIcon title="敏感人员资料需要单独权限" description="证件、入境和离境字段已隐藏。" />}
    {canViewAttachments && dossier.intake_id && attachmentFields.length > 0 && <Space wrap>
      {attachmentFields.map(field => <Button key={field} type="link" href={`/api/v1/hr/onboarding-materials/${dossier.intake_id}/attachments/${field}/`} target="_blank" rel="noopener noreferrer">查看{attachmentLabels[field] || '资料附件'}</Button>)}
    </Space>}
  </div>;
}
