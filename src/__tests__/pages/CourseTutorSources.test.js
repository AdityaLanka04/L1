import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter, Routes, Route, useLocation } from 'react-router-dom';
import '@testing-library/jest-dom';
import StudentDashboard from '../../pages/StudentDashboard';
import { apiRequest } from '../../config/api';

jest.mock('../../config/api', () => ({ apiRequest: jest.fn() }));
jest.mock('../../components/CerbylSidebar', () => ({ quickLinks }) => <nav>{quickLinks.map(l => <button key={l.label} onClick={l.onClick}>{l.label}</button>)}</nav>);
jest.mock('../../components/ClassWorkspaceDialog', () => () => null);
jest.mock('../../components/InstitutionNextStep', () => () => null);

function ChatProbe() {
  const { state } = useLocation();
  return <output data-testid="handoff">{JSON.stringify(state)}</output>;
}

const dashboard = { summary: { average_mastery: 40, active_courses: 1, upcoming_assignments: 0, completed_assignments: 0 }, courses: [{ section_id: 4, title: 'Physics', code: 'PHYS11', section_name: 'Section A', organization_name: 'Northstar' }], assignments: [], class_health: [] };
const section = { id: 4, name: 'Section A', course_code: 'PHYS11', course_title: 'Physics', materials: [{ id: 1, title: 'Week 3', source_url: '/files/1' }] };

function mount(sync) {
  apiRequest.mockImplementation((path) => {
    if (path === '/institution/student/dashboard') return Promise.resolve(dashboard);
    if (path.endsWith('/class-sources')) return sync();
    if (path === '/institution/sections/4') return Promise.resolve(section);
    return Promise.resolve({ leaderboard: [] });
  });
  render(<MemoryRouter initialEntries={['/student']}><Routes><Route path="/student" element={<StudentDashboard />} /><Route path="/ai-chat" element={<ChatProbe />} /></Routes></MemoryRouter>);
}

beforeEach(() => apiRequest.mockReset());

it('attaches synced class sources when opening Course Tutor', async () => {
  mount(() => Promise.resolve({ doc_ids: ['doc-a', 'doc-b'], added: 1, skipped: [] }));
  await waitFor(() => expect(apiRequest).toHaveBeenCalledWith('/institution/student/dashboard'));
  fireEvent.click((await screen.findAllByRole('button', { name: /Course Tutor/ }))[0]);
  const state = JSON.parse((await screen.findByTestId('handoff')).textContent);
  expect(apiRequest).toHaveBeenCalledWith('/institution/sections/4/class-sources', { method: 'POST' });
  expect(state.contextDocIds).toEqual(['doc-a', 'doc-b']);
  expect(state.courseScope.attachedCount).toBe(2);
  expect(state.conversationContext).toMatch(/attached as context documents/);
});

it('still opens Course Tutor with material titles if the sync fails', async () => {
  mount(() => Promise.reject(new Error('Context store unavailable')));
  fireEvent.click((await screen.findAllByRole('button', { name: /Course Tutor/ }))[0]);
  const state = JSON.parse((await screen.findByTestId('handoff')).textContent);
  expect(state.contextDocIds).toEqual([]);
  expect(state.conversationContext).toMatch(/Week 3/);
});
