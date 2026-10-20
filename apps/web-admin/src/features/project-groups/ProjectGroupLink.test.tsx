import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { ProjectGroupLink } from './ProjectGroupLink';

it.each(['UNKNOWN', 'FAILED', 'PENDING', 'RUNNING'])('does not link an unverified %s group', state => {
  render(<ProjectGroupLink state={state} chatId="oc_observed" />);
  expect(screen.queryByRole('link')).not.toBeInTheDocument();
});
it('does not treat a malformed identifier as a link', () => {
  render(<ProjectGroupLink state="SUCCEEDED" chatId="javascript:alert(1)" />);
  expect(screen.queryByRole('link')).not.toBeInTheDocument();
});
