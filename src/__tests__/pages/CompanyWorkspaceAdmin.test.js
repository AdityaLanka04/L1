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

describe('invitation emails', () => {
  const withInvites = (emailDelivery) => {
    calls = [];
    institution.mockImplementation((path, body, method) => {
      calls.push([path, body, method]);
      if (path === '/companies') return Promise.resolve([{ id: 1, name: 'Example School', role: 'owner' }]);
      if (path === '/companies/1' && body === undefined) return Promise.resolve({ ...school(), email_delivery: emailDelivery, invitations: [
        { id: 3, email: 'late@example.com', role: 'student', status: 'expired', delivery: 'sent', delivered_at: '2026-12-01T10:00:00' },
        { id: 2, email: 'pending@example.com', role: 'educator', status: 'pending', delivery: 'sent', delivered_at: '2026-12-20T10:00:00' },
      ] });
      if (path === '/companies/1/invitations') return Promise.resolve({ emailed: 1, failed: 1, invitations: [
        { email: 'a@example.com', path: '/join-company?invite=aaa', delivery: 'sent', email_error: null },
        { email: 'b@example.com', path: '/join-company?invite=bbb', delivery: 'failed', email_error: 'The mail server refused this address.' },
      ] });
      if (path.endsWith('/resend')) return Promise.resolve({ email: 'late@example.com', path: '/join-company?invite=new', delivery: emailDelivery ? 'sent' : 'link' });
      return Promise.resolve({});
    });
    render(<MemoryRouter><CompanyWorkspace /></MemoryRouter>);
  };

  it('emails invitations and offers links only for the ones that could not be sent', async () => {
    withInvites(true); await tab('Invitations');
    expect(screen.getByText(/Cerbyl emails each person their link/)).toBeInTheDocument();
    expect(screen.getByLabelText('Email the invitations now')).toBeChecked();
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'a@example.com' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send invitations for Example School' }));
    await waitFor(() => expect(calls).toContainEqual(['/companies/1/invitations', { send_email: true, entries: [{ email: 'a@example.com', role: 'student', section_id: null }] }, undefined]));
    expect(await screen.findByText('Emailed')).toBeInTheDocument();
    expect(screen.getByText('Not emailed')).toBeInTheDocument();
    expect(screen.getByText(/refused this address. Share the link below instead./)).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: 'Copy invitation' })).toHaveLength(1);
    expect(screen.getByText(/emailed 20 Dec|emailed Dec 20/)).toBeInTheDocument();
  });

  it('resends pending and expired invitations', async () => {
    withInvites(true); await tab('Invitations');
    const row = screen.getByText('late@example.com').closest('.b2b-row');
    expect(within(row).queryByRole('button', { name: 'Revoke' })).not.toBeInTheDocument();
    fireEvent.click(within(row).getByRole('button', { name: 'Resend' }));
    await waitFor(() => expect(calls).toContainEqual(['/companies/1/invitations/3/resend', {}, undefined]));
    expect(await screen.findByRole('status')).toHaveTextContent('A new link was sent to late@example.com');
  });

  it('falls back to copyable links when the server cannot send email', async () => {
    withInvites(false); await tab('Invitations');
    expect(screen.getByText(/email is not set up on this server/)).toBeInTheDocument();
    expect(screen.queryByLabelText('Email the invitations now')).not.toBeInTheDocument();
    fireEvent.click(within(screen.getByText('late@example.com').closest('.b2b-row')).getByRole('button', { name: 'New link' }));
    expect(await screen.findByText('Link to share')).toBeInTheDocument();
    expect(screen.getByText(/join-company\?invite=new/)).toBeInTheDocument();
  });
});

describe('class and group teachers', () => {
  const staffed = () => {
    const base = school();
    base.members.push(person(6, 'Nisha', 'educator'));
    base.sections[0] = { ...base.sections[0], instructor_id: 2, co_teacher_ids: [6] };
    base.sections[1] = { ...base.sections[1], instructor_id: 2, co_teacher_ids: [] };
    base.groups[0] = { ...base.groups[0], teacher_ids: [1] };
    return base;
  };
  const mountStaffed = () => {
    calls = [];
    institution.mockImplementation((path, body, method) => {
      calls.push([path, body, method]);
      if (path === '/companies') return Promise.resolve([{ id: 1, name: 'Example School', role: 'owner' }]);
      if (path === '/companies/1' && body === undefined) return Promise.resolve(staffed());
      return Promise.resolve({});
    });
    render(<MemoryRouter><CompanyWorkspace /></MemoryRouter>);
  };

  it('adds and removes co-teachers and changes the lead', async () => {
    mountStaffed(); await tab('Cohorts');
    const math = screen.getByText('MATH11 · Maths').closest('article');
    fireEvent.click(within(math).getByText(/^Teachers \(2 \+ Class 11 group\)/));
    expect(within(math).getByText('Co-teacher · same access as the lead')).toBeInTheDocument();
    expect(within(math).getByText('Teaches the whole Class 11 group')).toBeInTheDocument();
    const coRow = within(math).getByText('Co-teacher · same access as the lead').closest('li');
    fireEvent.click(within(coRow).getByRole('button', { name: 'Remove' }));
    fireEvent.click(within(coRow).getByRole('button', { name: 'Remove from MATH11' }));
    await waitFor(() => expect(calls).toContainEqual(['/companies/1/sections/7/teachers', { lead_id: 2, co_teacher_ids: [] }, 'PUT']));

    const phys = screen.getByText('PHYS11 · Physics').closest('article');
    fireEvent.change(within(phys).getByLabelText('Add a co-teacher'), { target: { value: '6' } });
    fireEvent.click(within(phys).getByRole('button', { name: 'Add co-teacher' }));
    await waitFor(() => expect(calls).toContainEqual(['/companies/1/sections/8/teachers', { lead_id: 2, co_teacher_ids: [6] }, 'PUT']));
    // Promoting a co-teacher to lead drops them from the co-teacher list.
    fireEvent.change(within(math).getByLabelText('Lead teacher for MATH11 · A'), { target: { value: '6' } });
    await waitFor(() => expect(calls).toContainEqual(['/companies/1/sections/7/teachers', { lead_id: 6, co_teacher_ids: [] }, 'PUT']));
    expect(await screen.findByRole('status')).toHaveTextContent('Nisha now leads MATH11 · A.');
  });

  it('assigns teachers to a whole group', async () => {
    mountStaffed(); await tab('Groups');
    expect(screen.getByText(/including cohorts added to the group later/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Assign a teacher to Class 11'), { target: { value: '6' } });
    fireEvent.click(screen.getByRole('button', { name: 'Assign to group' }));
    await waitFor(() => expect(calls).toContainEqual(['/companies/1/groups/5/teachers', { user_id: 6 }, undefined]));
    expect(await screen.findByRole('status')).toHaveTextContent('Nisha now teaches every Class 11 cohort.');
    fireEvent.click(screen.getAllByRole('button', { name: 'Remove' })[0]);
    fireEvent.click(screen.getByRole('button', { name: 'Remove from Class 11' }));
    await waitFor(() => expect(calls).toContainEqual(['/companies/1/groups/5/teachers/1', {}, 'DELETE']));
  });
});

describe('online billing', () => {
  const billing = (over = {}) => ({ enabled: true, seat_price_minor: 120000, currency: 'inr', min_seats: 10, terms: [6, 12], payments: [
    { id: 2, seats: 40, months: 12, amount_minor: 4800000, currency: 'inr', status: 'paid', created_at: '2026-12-01T10:00:00', paid_at: '2026-12-01T10:05:00', license_expires_at: '2027-12-01T00:00:00' }], ...over });
  const mountBilling = (info = billing(), extra = () => undefined) => {
    calls = [];
    institution.mockImplementation((path, body, method) => {
      calls.push([path, body, method]);
      const custom = extra(path, body); if (custom) return custom;
      if (path === '/companies') return Promise.resolve([{ id: 1, name: 'Example School', role: 'owner' }]);
      if (path === '/companies/1' && body === undefined) return Promise.resolve(school());
      if (path === '/companies/1/billing') return Promise.resolve(info);
      if (path.endsWith('/checkout')) return Promise.resolve({ checkout_url: 'https://checkout.stripe.test/cs_1' });
      return Promise.resolve({});
    });
    render(<MemoryRouter><CompanyWorkspace /></MemoryRouter>);
  };
  let assign;
  beforeEach(() => { assign = jest.fn(); delete window.location; window.location = { assign, search: '', pathname: '/company', origin: 'http://localhost' }; window.history.replaceState = jest.fn(); });

  it('prices seats on the page and sends the owner to Stripe', async () => {
    mountBilling(); await tab('Billing');
    const seats = await screen.findByLabelText(/^Seats/);
    expect(seats).toHaveValue(40);  // the current seat limit
    expect(seats).toHaveAttribute('min', '10');
    fireEvent.change(seats, { target: { value: '30' } });
    fireEvent.click(screen.getByLabelText(/^6 months/));
    expect(screen.getByText(/30 seats ×/)).toBeInTheDocument();
    expect(screen.getByText(/18,000/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Pay securely with Stripe/ }));
    await waitFor(() => expect(calls).toContainEqual(['/companies/1/billing/checkout', { seats: 30, months: 6 }, undefined]));
    await waitFor(() => expect(assign).toHaveBeenCalledWith('https://checkout.stripe.test/cs_1'));
    expect(screen.getByText(/40 seats, 12 months/)).toBeInTheDocument();
  });

  it('confirms the payment when returning from Stripe', async () => {
    window.location.search = '?billing=success&session_id=cs_1';
    mountBilling(billing(), (path) => path.endsWith('/sync') ? Promise.resolve({ status: 'paid', seats: 60, license_expires_at: '2027-12-31T00:00:00' }) : undefined);
    await waitFor(() => expect(calls).toContainEqual(['/companies/1/billing/sync', { session_id: 'cs_1' }, undefined]));
    expect(await screen.findByRole('status')).toHaveTextContent('Payment received. Your licence now has 60 seats');
    expect(window.history.replaceState).toHaveBeenCalledWith(null, '', '/company');
  });

  it('explains invoicing when online payment is off', async () => {
    mountBilling(billing({ enabled: false, payments: [] })); await tab('Billing');
    expect(await screen.findByText(/Contact your Cerbyl operator for an invoice/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Pay securely/ })).not.toBeInTheDocument();
  });
});
