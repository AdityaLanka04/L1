import { act, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import RateLimitHandler from '../../components/RateLimitHandler';

const mockToast = jest.fn();
jest.mock('../../contexts/ToastContext', () => ({ useToast: () => ({ showToast: mockToast }) }));

test('the exhausted notice closes at the account reset time and refreshes usage', () => {
  jest.useFakeTimers();
  jest.setSystemTime(new Date('2026-12-15T18:29:59Z'));
  const refresh = jest.fn();
  window.addEventListener('brainwave:token-usage-refresh', refresh);
  const { unmount } = render(<MemoryRouter><RateLimitHandler /></MemoryRouter>);
  act(() => window.dispatchEvent(new CustomEvent('brainwave:token-limit-exceeded', {
    detail: { currentPlanName: 'Starter', usedTokens: 100000, includedTokens: 100000,
      resetAt: '2026-12-15T18:30:00Z', resetAfterSeconds: 1, windowDays: 1 },
  })));
  expect(screen.getByRole('dialog')).toBeInTheDocument();
  act(() => jest.advanceTimersByTime(1000));
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  expect(refresh).toHaveBeenCalledTimes(1);
  unmount();
  window.removeEventListener('brainwave:token-usage-refresh', refresh);
  jest.useRealTimers();
});
