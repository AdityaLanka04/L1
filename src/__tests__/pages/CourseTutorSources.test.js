import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter, Routes, Route, useLocation } from 'react-router-dom';
import '@testing-library/jest-dom';
import { attachClassSources } from '../../services/classSources';
import StudentDashboard from '../../pages/StudentDashboard';
import { apiRequest } from '../../config/api';

jest.mock('../../config/api', () => ({ apiRequest: jest.fn() }));
jest.mock('../../components/CerbylSidebar', () => ({ quickLinks }) => <nav>{quickLinks.map(l => <button key={l.label} onClick={l.onClick}>{l.label}</button>)}</nav>);
jest.mock('../../components/ClassWorkspaceDialog', () => () => null);
jest.mock('../../components/InstitutionNextStep', () => () => null);

function ChatProbe() {
  const { pathname } = useLocation();
  return <output data-testid="handoff">{pathname}</output>;
}

const dashboard = { summary: { average_mastery: 40, active_courses: 1, upcoming_assignments: 0, completed_assignments: 0 }, courses: [{ section_id: 4, title: 'Physics', code: 'PHYS11', section_name: 'Section A', organization_name: 'Northstar' }], assignments: [], class_health: [] };
beforeEach(() => apiRequest.mockReset());

it('opens a class-bound conversation before any file processing', async () => {
  apiRequest.mockImplementation(path => {
    if (path === '/institution/student/dashboard') return Promise.resolve(dashboard);
    if (path === '/institution/sections/4/tutor') return Promise.resolve({ id: 12 });
    return Promise.resolve({ leaderboard: [] });
  });
  render(<MemoryRouter initialEntries={['/student']}><Routes><Route path="/student" element={<StudentDashboard />} /><Route path="/ai-chat/:chatId" element={<ChatProbe />} /></Routes></MemoryRouter>);
  fireEvent.click((await screen.findAllByRole('button', { name: /Course Tutor/ }))[0]);
  expect(await screen.findByTestId('handoff')).toHaveTextContent('/ai-chat/12');
  expect(apiRequest).toHaveBeenCalledWith('/institution/sections/4/tutor', { method: 'POST', body: '{"use_context_hub":true}' });
  expect(apiRequest.mock.calls.some(([url]) => url.includes('class-sources'))).toBe(false);
});

it('attaches ready files first, continues after a failed import and stops on navigation', async () => {
  let active = true;
  apiRequest.mockResolvedValueOnce({ doc_ids: ['ready'], pending: [1, 2, 3, 4] })
    .mockRejectedValueOnce(new Error('Broken link'))
    .mockResolvedValueOnce({ doc_ids: ['second'] })
    .mockImplementationOnce(async () => { active = false; return { doc_ids: ['late'] }; });
  const progress = jest.fn();
  await attachClassSources(4, progress, () => active);
  expect(progress.mock.calls).toEqual([[['ready'], 4, 0], [[], 3, 1], [['second'], 2, 1]]);
  expect(apiRequest).toHaveBeenCalledTimes(4);
});
