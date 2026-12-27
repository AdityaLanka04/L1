import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import '@testing-library/jest-dom';
import CompanyWorkspace from '../../pages/CompanyWorkspace';
import { institution } from '../../services/institutionService';

jest.mock('../../services/institutionService', () => ({ ...jest.requireActual('../../services/institutionService'), institution: jest.fn() }));
jest.mock('../../components/InstitutionPortalShell', () => ({ children }) => <main>{children}</main>);
jest.mock('../../utils/institutionSession', () => ({ clearAccountSession: jest.fn() }));

const person = (id, name, role, status = 'active') => ({ id: id * 10, role, status, user: { id, display_name: name, email: `${name.toLowerCase()}@example.com` } });
const school = () => ({
  id: 1, name: 'Example School',
  license: { plan: 'annual', active: 4, reserved: 1, seat_limit: 40, expires_at: '2027-06-30T00:00:00' },
  members: [person(1, 'Owner', 'owner'), person(2, 'Teacher', 'educator'), person(3, 'Asha', 'student'), person(4, 'Ravi', 'student')],
  groups: [{ id: 5, name: 'Class 11', status: 'active', section_ids: [7, 8], students: 1 }],
  sections: [
    { id: 7, code: 'MATH11', title: 'Maths', name: 'A', status: 'active', group_id: 5, students: 1, roster: [{ id: 3, name: 'Asha', email: 'asha@example.com' }] },
    { id: 8, code: 'PHYS11', title: 'Physics', name: 'A', status: 'active', group_id: 5, students: 0, roster: [] },
  ],
  invitations: [],
  audit: [
    { id: 2, action: 'group_created', detail: 'Class 11', created_at: '2026-12-20T10:00:00', actor: 'Owner' },
    { id: 1, action: 'members_invited', detail: 'Reserved 1 seats.', created_at: '2026-12-19T10:00:00', actor: 'Owner' },
  ],
});

let calls;
function mount(companies = [{ id: 1, name: 'Example School', role: 'owner' }]) {
  calls = [];
  institution.mockImplementation((path, body, method) => {
    calls.push([path, body, method]);
    if (path === '/companies') return Promise.resolve(companies);
    if (path === '/companies/1' && body === undefined) return Promise.resolve(school());
    return Promise.resolve({});
  });
  render(<MemoryRouter><CompanyWorkspace /></MemoryRouter>);
}
const tab = async name => fireEvent.click(await screen.findByRole('button', { name, exact: true }));

beforeEach(() => institution.mockReset());

it('shows seat use and licence expiry on the overview', async () => {
  mount();
  expect(await screen.findByText(/Annual licence · Ends/)).toBeInTheDocument();
  expect(screen.getByText('Seats available').nextSibling).toHaveTextContent('35 of 40');
});

it('removes one student from one cohort after confirmation', async () => {
  mount(); await tab('Cohorts');
  fireEvent.click(screen.getByText('Students in this cohort (1)'));
  fireEvent.click(screen.getByRole('button', { name: 'Remove' }));
  expect(calls.some(([p]) => p.includes('/enrollments/'))).toBe(false);
  fireEvent.click(screen.getByRole('button', { name: 'Remove from MATH11' }));
  await waitFor(() => expect(calls).toContainEqual(['/companies/1/sections/7/enrollments/3', {}, 'DELETE']));
  expect(await screen.findByRole('status')).toHaveTextContent('Asha was removed from MATH11 · A');
});

it('moves a cohort between groups and archives it from the cohort list', async () => {
  mount(); await tab('Cohorts');
  fireEvent.change(screen.getByLabelText('Group for PHYS11 · A'), { target: { value: '' } });
  await waitFor(() => expect(calls).toContainEqual(['/companies/1/sections/8/group', { group_id: null }, 'PUT']));
  expect(await screen.findByRole('status')).toHaveTextContent('Cohort removed from its group.');
  fireEvent.click(screen.getAllByRole('button', { name: 'Archive cohort' })[0]);
  await waitFor(() => expect(calls).toContainEqual(['/companies/1/sections/7', { status: 'archived' }, 'PATCH']));
});

it('creates a group and enrols a student across all its cohorts', async () => {
  mount(); await tab('Groups');
  expect(screen.getByText('MATH11 · A')).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('New group name'), { target: { value: 'NEET' } });
  fireEvent.click(screen.getByRole('button', { name: 'Create group' }));
  await waitFor(() => expect(calls).toContainEqual(['/companies/1/groups', { name: 'NEET' }, undefined]));
  fireEvent.change(screen.getByLabelText('Enrol a student in every Class 11 cohort'), { target: { value: '4' } });
  fireEvent.click(screen.getByRole('button', { name: 'Enrol across group' }));
  await waitFor(() => expect(calls).toContainEqual(['/companies/1/groups/5/enrollments', { student_id: 4 }, undefined]));
});

it('transfers ownership to a teacher only after confirmation', async () => {
  mount(); await tab('People');
  const row = screen.getByText('teacher@example.com').closest('tr');
  fireEvent.click(within(row).getByRole('button', { name: 'Make owner' }));
  expect(within(row).getByText(/lose access to this admin portal/)).toBeInTheDocument();
  institution.mockImplementation((path, body, method) => { calls.push([path, body, method]); return Promise.resolve(path === '/companies' ? [{ id: 1, name: 'Example School', role: 'educator' }] : {}); });
  fireEvent.click(within(row).getByRole('button', { name: 'Transfer ownership' }));
  await waitFor(() => expect(calls).toContainEqual(['/companies/1/transfer-ownership', { membership_id: 20 }, undefined]));
  expect(await screen.findByRole('status')).toHaveTextContent('Teacher now owns Example School');
  // Students can never be offered ownership.
  expect(screen.queryByRole('button', { name: 'Make owner' })).not.toBeInTheDocument();
});

it('deactivates a member after confirmation and filters the audit log', async () => {
  mount(); await tab('People');
  const row = screen.getByText('ravi@example.com').closest('tr');
  fireEvent.click(within(row).getByRole('button', { name: 'Deactivate' }));
  fireEvent.click(within(row).getByRole('button', { name: 'Confirm deactivation' }));
  await waitFor(() => expect(calls).toContainEqual(['/companies/1/members/40', { status: 'inactive' }, 'PATCH']));
  await tab('Activity');
  expect(screen.getAllByText('By Owner')).toHaveLength(2);
  fireEvent.change(screen.getByLabelText('Show'), { target: { value: 'group' } });
  expect(screen.getByText('Group created')).toBeInTheDocument();
  expect(screen.queryByText('Members invited')).not.toBeInTheDocument();
});
