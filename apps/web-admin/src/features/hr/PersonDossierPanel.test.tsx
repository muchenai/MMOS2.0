import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import type { Schema } from '../projects/api';
import { PersonDossierPanel } from './PersonDossierPanel';

const { post } = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { POST: post } }));

const ok = (data: unknown) => ({ data, response: new Response() });

function makeDossier(identityNumber: string | null): Schema['PersonDossier'] {
  return {
    state: 'AVAILABLE',
    submitted_at: '2026-12-01T01:00:00Z',
    approval_attachments: [],
    approved_info_review_required: false,
    attachment_fields: [],
    values: {
      gender: '女',
      phone: '13800001111',
      address: '重庆渝北区示例路',
      emergency_name: '联系人甲',
      emergency_relationship: '朋友',
      emergency_phone: '13900002222',
      education: '本科',
      school: '重庆测试大学',
      major: '软件工程',
      graduation: '2025-06',
      english: 'CET-6',
      identity_type: '中国大陆居民',
      identity_number: identityNumber,
    },
  };
}

function makeSource(fields: { name: string; value: unknown }[]): Schema['PersonFeishuSource'] {
  return {
    state: 'AVAILABLE',
    source: 'FEISHU_PERSONNEL_MASTER',
    source_record_id: 'rec_1',
    mapped_field_count: fields.length,
    mapping_digest: 'a'.repeat(64),
    last_attempt_at: '2026-12-01T01:00:00Z',
    last_success_at: '2026-12-01T01:00:00Z',
    failure_reason: null,
    fields: fields.map(item => ({
      name: item.name,
      field_id: `fld_${item.name}`,
      value: item.value,
      redacted: false,
    })),
  };
}

describe('PersonDossierPanel 受控查看完整证件号码', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    post.mockReset();
  });

  it('无敏感权限时不渲染证件资料区块与查看完整号码按钮', () => {
    render(
      <AppProviders>
        <PersonDossierPanel
          personId={11}
          dossier={makeDossier('**************4865')}
          source={makeSource([{ name: '身份证号', value: '**************4865' }])}
          canViewSensitive={false}
        />
      </AppProviders>,
    );
    expect(screen.queryByText('证件资料')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '查看完整号码' })).not.toBeInTheDocument();
    expect(screen.getByText('敏感人员资料需要单独权限')).toBeInTheDocument();
  });

  it('有权限时默认展示星号，点击查看完整号码调 reveal 接口并支持隐藏', async () => {
    post.mockResolvedValue(
      ok({
        identity_number: '500101199001014865',
        identity_card_number: '500101199001014865',
        return_permit_number: 'H12348888',
        taiwan_permit_number: null,
        passport_number: null,
      }),
    );

    render(
      <AppProviders>
        <PersonDossierPanel
          personId={11}
          dossier={makeDossier('**************4865')}
          source={makeSource([
            { name: '身份证号', value: '**************4865' },
            { name: '港澳通行证', value: '*****8888' },
          ])}
          canViewSensitive
        />
      </AppProviders>,
    );

    // 默认显示星号，不出现明文，且仅在有值的 3 个证件字段旁展示按钮（台胞证/护照为空无按钮）
    expect(screen.getAllByText('**************4865')).toHaveLength(2);
    expect(screen.getByText('*****8888')).toBeInTheDocument();
    expect(screen.queryByText('500101199001014865')).not.toBeInTheDocument();
    const revealButtons = screen.getAllByRole('button', { name: '查看完整号码' });
    expect(revealButtons).toHaveLength(3);

    fireEvent.click(revealButtons[0]);

    expect(await screen.findByText('500101199001014865')).toBeInTheDocument();
    expect(post).toHaveBeenCalledWith(
      '/api/v1/hr/people/{person_id}/dossier/sensitive/reveal',
      expect.objectContaining({
        params: { path: { person_id: 11 } },
        signal: expect.any(AbortSignal),
      }),
    );

    const hideButton = screen.getByRole('button', { name: '隐藏' });
    fireEvent.click(hideButton);

    await waitFor(() => {
      expect(screen.queryByText('500101199001014865')).not.toBeInTheDocument();
    });
    expect(screen.getAllByText('**************4865')).toHaveLength(2);
  });

  it('切换 personId 时取消未完成请求、清空明文并丢弃过期异步响应', async () => {
    let resolveFirst: ((value: unknown) => void) | undefined;
    let firstSignal: AbortSignal | undefined;
    post.mockImplementation((_path: string, options?: { signal?: AbortSignal }) => {
      firstSignal = options?.signal;
      return new Promise(resolve => {
        resolveFirst = resolve;
      });
    });

    const view = render(
      <AppProviders>
        <PersonDossierPanel
          personId={101}
          dossier={makeDossier('**************1111')}
          canViewSensitive
        />
      </AppProviders>,
    );

    fireEvent.click(screen.getByRole('button', { name: '查看完整号码' }));
    expect(firstSignal?.aborted).toBe(false);

    // 快速切换到员工 102
    view.rerender(
      <AppProviders>
        <PersonDossierPanel
          personId={102}
          dossier={makeDossier('**************2222')}
          canViewSensitive
        />
      </AppProviders>,
    );
    expect(firstSignal?.aborted).toBe(true);

    // 即使旧响应迟到返回，也绝对不能显示员工 101 的身份证号
    await act(async () => {
      resolveFirst?.(
        ok({
          identity_number: '500101199001011111',
          identity_card_number: '500101199001011111',
          return_permit_number: null,
          taiwan_permit_number: null,
          passport_number: null,
        }),
      );
      await Promise.resolve();
    });

    expect(screen.queryByText('500101199001011111')).not.toBeInTheDocument();
    expect(screen.getByText('**************2222')).toBeInTheDocument();
  });

  it('切换页签（active=false）后立即清空已展示明文，失败时保留原脱敏展示并提示错误', async () => {
    post.mockResolvedValueOnce(
      ok({
        identity_number: '500101199001014865',
        identity_card_number: '500101199001014865',
        return_permit_number: null,
        taiwan_permit_number: null,
        passport_number: null,
      }),
    );

    const view = render(
      <AppProviders>
        <PersonDossierPanel
          personId={11}
          active
          dossier={makeDossier('**************4865')}
          canViewSensitive
        />
      </AppProviders>,
    );

    fireEvent.click(screen.getByRole('button', { name: '查看完整号码' }));
    expect(await screen.findByText('500101199001014865')).toBeInTheDocument();

    // 切离人员档案页签
    view.rerender(
      <AppProviders>
        <PersonDossierPanel
          personId={11}
          active={false}
          dossier={makeDossier('**************4865')}
          canViewSensitive
        />
      </AppProviders>,
    );
    // 再切回，必须已恢复脱敏态
    view.rerender(
      <AppProviders>
        <PersonDossierPanel
          personId={11}
          active
          dossier={makeDossier('**************4865')}
          canViewSensitive
        />
      </AppProviders>,
    );
    expect(screen.queryByText('500101199001014865')).not.toBeInTheDocument();
    expect(screen.getByText('**************4865')).toBeInTheDocument();

    // 后端返回 403 时友好提示且不破坏原脱敏展示
    post.mockResolvedValueOnce({
      error: { detail: '没有权限查看敏感证件资料' },
      response: new Response(null, { status: 403 }),
    });
    fireEvent.click(screen.getByRole('button', { name: '查看完整号码' }));
    expect(await screen.findByText('无法查看完整证件号码')).toBeInTheDocument();
    expect(screen.getByText('没有权限查看敏感证件资料')).toBeInTheDocument();
    expect(screen.getByText('**************4865')).toBeInTheDocument();
  });
});
