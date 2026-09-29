import { App as AntdApp, ConfigProvider } from 'antd';
import type { PropsWithChildren } from 'react';
import zhCN from 'antd/locale/zh_CN';
import { enterpriseTheme } from '@mmos/ui';
import '@mmos/ui/styles.css';

export function AppProviders({ children }: PropsWithChildren) {
  return (
    <ConfigProvider locale={zhCN} theme={enterpriseTheme}>
      <AntdApp>{children}</AntdApp>
    </ConfigProvider>
  );
}
