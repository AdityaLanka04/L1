import { act, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import DashboardCerbyl from '../../pages/DashboardCerbyl';

jest.mock('../../components/CerbylSidebar', () => () => null);
jest.mock('../../components/ThemeSwitcher', () => () => null);
jest.mock('../../hooks/useCerbylCardMotion', () => () => ({}));
jest.mock('../../contexts/NotificationContext', () => ({
  useNotifications: () => ({ notifications: [], unreadCount: 0 }),
}));

beforeEach(() => {
  jest.useFakeTimers();
  jest.setSystemTime(new Date('2026-12-15T18:29:59Z'));
  localStorage.setItem('username', 'learner');
  localStorage.setItem('token', 'test-token');
  global.ResizeObserver = class { observe() {} disconnect() {} };
});

afterEach(() => {
  jest.useRealTimers();
  localStorage.clear();
});

test('refresh replaces yesterday’s exhausted total even after live token events', async () => {
  let total = 99900;
  let resetAt = '2026-12-15T18:30:00Z';
  global.fetch = jest.fn(async (url) => ({
    ok: true,
    json: async () => String(url).includes('/subscription/overview') ? {
      currentPlanId: 'starter',
      currentPlan: { name: 'Starter', included_tokens_daily: 100000 },
      usage: { total_tokens: total, reset_at: resetAt },
    } : {},
  }));
  await act(async () => { render(<MemoryRouter><DashboardCerbyl /></MemoryRouter>); });
  const meter = () => screen.getByRole('progressbar', { name: 'Daily token usage' });
  expect(screen.getByText('99,900 used / 100K')).toBeInTheDocument();

  act(() => window.dispatchEvent(new CustomEvent('brainwave:token-usage-updated', {
    detail: { usedTokens: 100000, tokenDelta: 100, includedTokens: 100000, resetAt },
  })));
  expect(meter()).toHaveAttribute('aria-valuenow', '100');
  expect(screen.getByText('100,000 used / 100K')).toBeInTheDocument();

  total = 0;
  resetAt = '2026-12-16T18:30:00Z';
  await act(async () => { jest.advanceTimersByTime(30000); });
  expect(meter()).toHaveAttribute('aria-valuenow', '0');
  expect(screen.getByText('0 used / 100K')).toBeInTheDocument();

  // A completed request's server total already includes its token delta.
  act(() => window.dispatchEvent(new CustomEvent('brainwave:token-usage-updated', {
    detail: { usedTokens: 250, tokenDelta: 100, includedTokens: 100000, resetAt },
  })));
  expect(screen.getByText('250 used / 100K')).toBeInTheDocument();
  expect(global.fetch.mock.calls.some(([url]) => String(url).includes('groq-daily-reset'))).toBe(false);
});
