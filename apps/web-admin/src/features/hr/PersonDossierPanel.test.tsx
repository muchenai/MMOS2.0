import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import type { Schema } from '../projects/api';
import { PersonDossierPanel } from './PersonDossierPanel';

const { post } = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { POST: post } }));

const ok = (data: unknown) => ({ data, response: new Response() });

function makeDossier(
  identityNumber: string | null,
  overrides: Partial<NonNullable<Schema['PersonDossier']['values']>> = {},
): Schema['PersonDossier'] {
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
      ...overrides,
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

    // 主字段收敛为「证件类别 + 证件号码」（不再重复展示「身份证号」），仅额外补充非空的回乡证，且隐藏出入境时间
    expect(screen.getByText('证件类别')).toBeInTheDocument();
    expect(screen.queryByText('证照类别')).not.toBeInTheDocument();
    expect(screen.getByText('身份证')).toBeInTheDocument();
    expect(screen.getByText('证件号码')).toBeInTheDocument();
    expect(screen.getAllByText('**************4865')).toHaveLength(1);
    expect(screen.getByText('回乡证')).toBeInTheDocument();
    expect(screen.getByText('*****8888')).toBeInTheDocument();
    expect(screen.queryByText('台胞证')).not.toBeInTheDocument();
    expect(screen.queryByText('护照号')).not.toBeInTheDocument();
    expect(screen.queryByText('首次入境时间')).not.toBeInTheDocument();
    expect(screen.queryByText('预计离境时间')).not.toBeInTheDocument();
    expect(screen.queryByText('500101199001014865')).not.toBeInTheDocument();
    const revealButtons = screen.getAllByRole('button', { name: '查看完整号码' });
    expect(revealButtons).toHaveLength(2);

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
    expect(screen.getAllByText('**************4865')).toHaveLength(1);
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

  it('大陆人员自动归类为身份证并隐藏出入境时间，仅展示证件类别与证件号码 2 项', () => {
    render(
      <AppProviders>
        <PersonDossierPanel
          personId={21}
          dossier={makeDossier(null, { identity_type: null })}
          source={makeSource([{ name: '身份证号', value: '**************7788' }])}
          canViewSensitive
        />
      </AppProviders>,
    );

    expect(screen.getByText('证件类别')).toBeInTheDocument();
    expect(screen.getByText('身份证')).toBeInTheDocument();
    expect(screen.getByText('证件号码')).toBeInTheDocument();
    expect(screen.getByText('**************7788')).toBeInTheDocument();
    expect(screen.queryByText('身份证号')).not.toBeInTheDocument();
    expect(screen.queryByText('回乡证')).not.toBeInTheDocument();
    expect(screen.queryByText('台胞证')).not.toBeInTheDocument();
    expect(screen.queryByText('护照号')).not.toBeInTheDocument();
    expect(screen.queryByText('首次入境时间')).not.toBeInTheDocument();
    expect(screen.queryByText('预计离境时间')).not.toBeInTheDocument();
  });

  it('非大陆人员归类标准中文并展示对应证件号码、首次入境时间与预计离境时间，且精准解密', async () => {
    post.mockResolvedValue(
      ok({
        identity_number: null,
        identity_card_number: null,
        return_permit_number: null,
        taiwan_permit_number: 'T12345678',
        passport_number: null,
      }),
    );

    render(
      <AppProviders>
        <PersonDossierPanel
          personId={22}
          dossier={makeDossier(null, { identity_type: '台湾居民来往大陆通行证' })}
          source={makeSource([
            { name: '台胞证', value: '*****5678' },
            { name: '首次入境时间', value: '2026-03-01' },
            { name: '预计离境时间', value: '2027-03-01' },
          ])}
          canViewSensitive
        />
      </AppProviders>,
    );

    expect(screen.getByText('证件类别')).toBeInTheDocument();
    expect(screen.getByText('台胞证')).toBeInTheDocument();
    expect(screen.getByText('证件号码')).toBeInTheDocument();
    expect(screen.getByText('*****5678')).toBeInTheDocument();
    expect(screen.getByText('首次入境时间')).toBeInTheDocument();
    expect(screen.getByText('2026-03-01')).toBeInTheDocument();
    expect(screen.getByText('预计离境时间')).toBeInTheDocument();
    expect(screen.getByText('2027-03-01')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '查看完整号码' }));
    expect(await screen.findByText('T12345678')).toBeInTheDocument();
  });

  it('identity_type 为空但有护照号时自动推断为护照并展示出入境时间', async () => {
    post.mockResolvedValue(
      ok({
        identity_number: null,
        identity_card_number: null,
        return_permit_number: null,
        taiwan_permit_number: null,
        passport_number: 'E99887766',
      }),
    );

    render(
      <AppProviders>
        <PersonDossierPanel
          personId={23}
          dossier={makeDossier(null, { identity_type: null })}
          source={makeSource([{ name: '护照号', value: '*****7766' }])}
          canViewSensitive
        />
      </AppProviders>,
    );

    expect(screen.getByText('护照')).toBeInTheDocument();
    expect(screen.getByText('*****7766')).toBeInTheDocument();
    expect(screen.getByText('首次入境时间')).toBeInTheDocument();
    expect(screen.getByText('预计离境时间')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '查看完整号码' }));
    expect(await screen.findByText('E99887766')).toBeInTheDocument();
  });

  it('大陆人员若存在历史出入境时间值时仍展示出入境时间，且多证件非空项均可解密', async () => {
    post.mockResolvedValue(
      ok({
        identity_number: '500101199001014865',
        identity_card_number: '500101199001014865',
        return_permit_number: null,
        taiwan_permit_number: null,
        passport_number: 'P11223344',
      }),
    );

    render(
      <AppProviders>
        <PersonDossierPanel
          personId={24}
          dossier={makeDossier('**************4865', { identity_type: '中国大陆居民身份证' })}
          source={makeSource([
            { name: '身份证号', value: '**************4865' },
            { name: '护照号', value: '*****3344' },
            { name: '首次入境时间', value: '2025-05-01' },
          ])}
          canViewSensitive
        />
      </AppProviders>,
    );

    expect(screen.getByText('身份证')).toBeInTheDocument();
    expect(screen.getByText('护照号')).toBeInTheDocument();
    expect(screen.getByText('首次入境时间')).toBeInTheDocument();
    expect(screen.getByText('2025-05-01')).toBeInTheDocument();
    expect(screen.getByText('预计离境时间')).toBeInTheDocument();

    const revealButtons = screen.getAllByRole('button', { name: '查看完整号码' });
    expect(revealButtons).toHaveLength(2);
    fireEvent.click(revealButtons[1]);
    expect(await screen.findByText('P11223344')).toBeInTheDocument();
  });

  it('无任何证件资料时显示证件类别与证件号码均为暂无资料且无查看按钮', () => {
    render(
      <AppProviders>
        <PersonDossierPanel
          personId={25}
          dossier={makeDossier(null, { identity_type: null })}
          canViewSensitive
        />
      </AppProviders>,
    );

    expect(screen.getByText('证件类别')).toBeInTheDocument();
    expect(screen.getByText('证件号码')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '查看完整号码' })).not.toBeInTheDocument();
    expect(screen.queryByText('首次入境时间')).not.toBeInTheDocument();
    expect(screen.queryByText('预计离境时间')).not.toBeInTheDocument();
  });
});
