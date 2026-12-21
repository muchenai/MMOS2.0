import { useEffect, useState } from 'react';
import { Alert, Button, Card, Checkbox, Collapse, Descriptions, Space, Tag, Typography } from 'antd';
import { ObjectDetailPage, PageState } from '@mmos/ui';
import type { components } from '@mmos/api-client';
import { erpApi } from '../../shared/api/client';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { spaLinkProps } from '../../shared/navigation/spaLink';
import { CliRequestError, cliFailureDetail, type CliFailureDetail } from './presentation';
import {
  describeGroupSummary,
  hasNestedStructure,
  isCollapsibleCodeField,
  isCompactAtomicValue,
  isPlainRecord,
  resolveFactLabel,
  shouldCollapseFactText,
  splitObjectEntries,
  summarizeFactText,
} from './planFacts';
import './cli-plan.css';

type Plan = NonNullable<components['schemas']['CliEnvelope_dict_']['data']>;

function CollapsibleFactText({ text, fieldKey }: { text: string; fieldKey?: string }) {
  const [expanded, setExpanded] = useState(false);
  const codeLike = isCollapsibleCodeField(fieldKey, text);
  const shouldCollapse = shouldCollapseFactText(text, fieldKey);

  if (!shouldCollapse) {
    if (isCompactAtomicValue(text)) {
      return <span className="cli-plan-value-text cli-plan-value-text--atomic">{text}</span>;
    }
    return <span className="cli-plan-value-text">{text}</span>;
  }

  return (
    <div className="cli-plan-collapsible-text">
      <Space size={[8, 4]} wrap align="baseline">
        {!expanded && (
          codeLike ? (
            <Typography.Text code style={{ overflowWrap: 'break-word', wordBreak: 'break-word' }}>
              {summarizeFactText(text, true)}
            </Typography.Text>
          ) : (
            <span className="cli-plan-value-text">
              {summarizeFactText(text, false)}
            </span>
          )
        )}
        <Typography.Text type="secondary" style={{ fontSize: 12, whiteSpace: 'nowrap' }}>
          共 {text.length} 字符
        </Typography.Text>
        <Button
          type="link"
          size="small"
          aria-expanded={expanded}
          style={{ paddingInline: 0, height: 'auto' }}
          onClick={() => setExpanded(value => !value)}
        >
          {expanded ? '收起' : '展开'}
        </Button>
      </Space>
      {expanded && (
        <div
          className={['cli-plan-expanded-text', codeLike ? 'cli-plan-expanded-text--code' : '']
            .filter(Boolean)
            .join(' ')}
          style={{
            maxHeight: 240,
            overflowY: 'auto',
          }}
        >
          {text}
        </div>
      )}
    </div>
  );
}

function PrimitiveArrayFacts({ items }: { items: unknown[] }) {
  if (items.length === 0) return <span className="cli-plan-empty">—</span>;
  const content = (
    <ul className="cli-plan-primitive-list">
      {items.map((item, index) => (
        <li key={index}>
          <Facts value={item} />
        </li>
      ))}
    </ul>
  );
  if (items.length > 5) {
    return (
      <div>
        <Typography.Text type="secondary">共 {items.length} 项</Typography.Text>
        <div className="cli-plan-list-scroll">{content}</div>
      </div>
    );
  }
  return content;
}

function ObjectArrayFacts({
  items,
  depth,
  showCount = true,
}: {
  items: unknown[];
  depth: number;
  showCount?: boolean;
}) {
  if (items.length === 0) return <span className="cli-plan-empty">—</span>;
  if (items.length === 1) {
    return <Facts value={items[0]} depth={depth} />;
  }
  const list = (
    <div className="cli-plan-array-list">
      {items.map((item, index) => (
        <div key={index} className="cli-plan-array-item">
          <div className="cli-plan-array-item-index">第 {index + 1} 项</div>
          <Facts value={item} depth={depth} />
        </div>
      ))}
    </div>
  );
  if (items.length > 5) {
    return (
      <div className="cli-plan-facts-stack">
        {showCount && <Typography.Text type="secondary">共 {items.length} 项</Typography.Text>}
        <div className="cli-plan-array-scroll">{list}</div>
      </div>
    );
  }
  return list;
}

function FactKeyValueList({ entries }: { entries: Array<[string, unknown]> }) {
  return (
    <div className="cli-plan-kv-wrap">
      <dl className="cli-plan-kv-list">
        {entries.map(([key, item]) => {
          const { zh } = resolveFactLabel(key);
          return (
            <div key={key} className="cli-plan-kv-row">
              <dt className="cli-plan-kv-label">
                {zh ? (
                  <>
                    <span className="cli-plan-kv-label-title">{zh}</span>
                    <span className="cli-plan-kv-label-key">{key}</span>
                  </>
                ) : (
                  <span className="cli-plan-kv-label-key cli-plan-kv-label-key--only">{key}</span>
                )}
              </dt>
              <dd className="cli-plan-kv-value">
                <Facts value={item} fieldKey={key} />
              </dd>
            </div>
          );
        })}
      </dl>
    </div>
  );
}

function NestedFactGroups({ entries, depth }: { entries: Array<[string, unknown]>; depth: number }) {
  const allKeys = entries.map(([key]) => key);
  const [activeKeys, setActiveKeys] = useState<string[]>(() => (depth === 0 ? allKeys : []));
  const allExpanded = allKeys.length > 0 && allKeys.every(key => activeKeys.includes(key));

  return (
    <div className="cli-plan-facts-stack">
      {depth === 0 && entries.length >= 2 && (
        <div className="cli-plan-nested-toolbar">
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            共 {entries.length} 组嵌套结构
          </Typography.Text>
          <Button
            type="link"
            size="small"
            style={{ paddingInline: 0, height: 'auto' }}
            onClick={() => setActiveKeys(allExpanded ? [] : allKeys)}
          >
            {allExpanded ? '全部收起' : '全部展开'}
          </Button>
        </div>
      )}
      <Collapse
        size="small"
        className="cli-plan-nested-collapse"
        activeKey={activeKeys}
        onChange={keys =>
          setActiveKeys(keys ? (Array.isArray(keys) ? keys.map(String) : [String(keys)]) : [])
        }
        items={entries.map(([key, item]) => {
          const { zh } = resolveFactLabel(key);
          const summary = describeGroupSummary(item);
          return {
            key,
            label: (
              <span className="cli-plan-nested-header">
                <span className="cli-plan-nested-title">
                  {zh && <span className="cli-plan-nested-title-zh">{zh}</span>}
                  <code className="cli-plan-nested-title-key">{key}</code>
                </span>
                {summary && <Tag className="cli-plan-nested-count">{summary}</Tag>}
              </span>
            ),
            children: Array.isArray(item)
              ? <ObjectArrayFacts items={item} depth={depth + 1} showCount={false} />
              : <Facts value={item} depth={depth + 1} />,
          };
        })}
      />
    </div>
  );
}

function Facts({ value, fieldKey, depth = 0 }: { value: unknown; fieldKey?: string; depth?: number }) {
  if (value === null || value === undefined) return <span className="cli-plan-empty">—</span>;
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="cli-plan-empty">—</span>;
    if (value.some(item => isPlainRecord(item) || Array.isArray(item))) {
      return <ObjectArrayFacts items={value} depth={depth} />;
    }
    return <PrimitiveArrayFacts items={value} />;
  }
  if (isPlainRecord(value)) {
    const entries = Object.entries(value);
    if (entries.length === 0) return <span className="cli-plan-empty">—</span>;
    const { scalarEntries, groupEntries } = splitObjectEntries(value);
    const groupSignature = groupEntries.map(([key]) => key).join(',');
    return (
      <div className="cli-plan-facts-stack">
        {scalarEntries.length > 0 && <FactKeyValueList entries={scalarEntries} />}
        {groupEntries.length > 0 && (
          <NestedFactGroups key={`${depth}:${groupSignature}`} entries={groupEntries} depth={depth} />
        )}
      </div>
    );
  }
  return <CollapsibleFactText text={String(value)} fieldKey={fieldKey} />;
}

export function CliPlanPage(props: { planId: string; navigate?: (path: string) => void }) {
  return <CliPlanPageContent key={props.planId} {...props} />;
}

function CliPlanPageContent({ planId, navigate }: { planId: string; navigate?: (path: string) => void }) {
  const valid = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(planId);
  const [plan, setPlan] = useState<Plan>();
  const [error, setError] = useState<CliFailureDetail | null>(null);
  const [checked, setChecked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [retry, setRetry] = useState(0);
  const [now, setNow] = useState(Date.now);

  useEffect(() => {
    if (!valid) return;
    const controller = new AbortController();
    void erpApi.GET('/api/v1/assistant/plans/{plan_id}/confirmation', {
      params: { path: { plan_id: planId } }, signal: controller.signal,
    }).then(({ data, error: failure, response }) => {
      if (controller.signal.aborted) return;
      if (!response.ok || !data?.ok || !data.data) {
        const detail = cliFailureDetail(failure ?? data, response);
        throw new CliRequestError(detail.message, detail.requestId);
      }
      setPlan(data.data); setError(null); setChecked(false);
    }).catch(cause => {
      if (!controller.signal.aborted) {
        setError(cause instanceof CliRequestError
          ? { message: cause.message, requestId: cause.requestId }
          : { message: '请求未完成，请稍后重试' });
      }
    });
    return () => controller.abort();
  }, [planId, valid, retry]);

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  const expired = plan && (!Number.isFinite(Date.parse(String(plan.expires_at))) || Date.parse(String(plan.expires_at)) <= now);
  const pending = plan?.status === 'PENDING' && !expired && !error;
  const wideBindings = plan ? hasNestedStructure(plan.bindings) : false;

  async function confirm() {
    if (!pending || !checked || busy) return;
    setBusy(true);
    try {
      const { data, error: failure, response } = await erpApi.POST('/api/v1/assistant/plans/{plan_id}/confirmation', {
        params: { path: { plan_id: planId } }, body: {},
      });
      if (!response.ok || !data?.ok || !data.data) {
        const detail = cliFailureDetail(failure ?? data, response);
        throw new CliRequestError(detail.message, detail.requestId);
      }
      setPlan(data.data); setChecked(false);
    } catch (cause) {
      setError(cause instanceof CliRequestError
        ? { message: cause.message, requestId: cause.requestId }
        : { message: '请求未完成，请稍后重试' });
    }
    finally { setBusy(false); }
  }

  return <ObjectDetailPage
    title="CLI 计划确认"
    description="Session 确认；不证明真人在场"
    back={navigate ? { label: '返回我的账号', onClick: () => navigate('/account') } : undefined}
    actions={<Button {...spaLinkProps('/account', navigate)}>取消并返回我的账号</Button>}
  >
    <Card className="cli-plan-page">
      <Space orientation="vertical" size={16} style={{ width: '100%', minWidth: 0 }}>
        {!valid ? <Alert type="error" title="计划链接无效，请从 CLI 重新获取。" /> : <>
          {error && <Alert
            type="error"
            title={error.message}
            description={error.requestId ? (
              <Typography.Text type="secondary" style={{ fontSize: 12, overflowWrap: 'anywhere' }}>
                请求编号：{error.requestId}
              </Typography.Text>
            ) : undefined}
            action={<Button disabled={busy} onClick={() => { setPlan(undefined); setError(null); setChecked(false); setRetry(value => value + 1); }}>重新读取</Button>}
          />}
          {!plan && !error && <PageState state="loading" />}
          {plan && <>
            <Descriptions className="cli-plan-overview" column={{ xs: 1, md: 2 }} bordered items={[
              { key: 'command', label: '命令', children: String(plan.command_id) },
              { key: 'revision', label: '命令修订', children: String(plan.operation_revision) },
              { key: 'status', label: '计划状态', children: String(plan.status) },
              { key: 'expires', label: '到期时间（确认不续期）', children: formatDateTime(String(plan.expires_at)) },
            ]} />
            <div className="cli-plan-sections-host">
              <div
                className={['cli-plan-sections', wideBindings ? 'cli-plan-sections--wide-bindings' : '']
                  .filter(Boolean)
                  .join(' ')}
                data-layout-mode={wideBindings ? 'wide-bindings' : 'balanced'}
              >
                <section className="cli-plan-section cli-plan-section--params" aria-label="规范参数">
                  <Typography.Title level={5} className="cli-plan-section-title">规范参数</Typography.Title>
                  <Facts value={plan.params} />
                </section>
                <section className="cli-plan-section cli-plan-section--bindings" aria-label="关联事实">
                  <Typography.Title level={5} className="cli-plan-section-title">关联事实与证据</Typography.Title>
                  <Facts value={plan.bindings} />
                </section>
                <section className="cli-plan-section cli-plan-section--impact" aria-label="实际影响">
                  <Typography.Title level={5} className="cli-plan-section-title">实际影响</Typography.Title>
                  <Facts value={plan.impact} />
                </section>
              </div>
            </div>
            <Alert type="info" title="确认后由 CLI 单独执行。AI 同时控制浏览器也可能完成 Session 确认。" description="取消时可直接离开此页，计划到期后失效。" />
            {expired && <Alert type="warning" title="计划已到期，请在 CLI 重新生成计划。" />}
            {plan.status === 'CONFIRMED' && !error && (
              <Alert
                type="success"
                title={
                  plan.confirmed_via_grant
                    ? '已通过设备委托一次授权自动确认，请直接返回 CLI 使用原计划和幂等键执行。'
                    : '已确认，请返回 CLI 使用原计划和幂等键执行。'
                }
              />
            )}
            <Checkbox checked={checked} disabled={!pending || busy} onChange={event => setChecked(event.target.checked)}>我已核对以上对象、动作和实际影响</Checkbox>
            <Button aria-label="确认此计划" type="primary" loading={busy} disabled={!pending || !checked} onClick={() => void confirm()}>确认此计划</Button>
          </>}
        </>}
      </Space>
    </Card>
  </ObjectDetailPage>;
}
