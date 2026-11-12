import { App as AntdApp, ConfigProvider } from 'antd';
import type { PropsWithChildren } from 'react';
import zhCN from 'antd/locale/zh_CN';
import { enterpriseTheme, ThemeVariables } from '@mmos/ui';
import '@mmos/ui/styles.css';
import { TypicalPageHostProvider } from '../components/hiui-design-runtime/typical-page-host';

export function AppProviders({ children }: PropsWithChildren) {
  return (
    <ConfigProvider locale={zhCN} theme={enterpriseTheme}>
      <ThemeVariables />
      <AntdApp>
        <TypicalPageHostProvider>{children}</TypicalPageHostProvider>
      </AntdApp>
    </ConfigProvider>
  );
}
