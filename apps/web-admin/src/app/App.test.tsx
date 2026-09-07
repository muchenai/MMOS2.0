import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { App } from './App';
import { AppProviders } from './AppProviders';

describe('App', () => {
  it('renders the architecture baseline', () => {
    render(
      <AppProviders>
        <App />
      </AppProviders>,
    );

    expect(screen.getByText('Enterprise ERP')).toBeInTheDocument();
    expect(screen.getByText('为单人开发收敛的企业经营管理 ERP')).toBeInTheDocument();
    expect(screen.queryByText('agent-service')).not.toBeInTheDocument();
  });
});
