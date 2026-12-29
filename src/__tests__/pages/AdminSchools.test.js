import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import '@testing-library/jest-dom';
import AdminSchools from '../../pages/AdminSchools';
import { apiRequest } from '../../config/api';

jest.mock('../../config/api', () => ({ apiRequest: jest.fn() }));
jest.mock('../../components/InstitutionPortalShell', () => ({ children }) => <main>{children}</main>);

const licence = (over = {}) => ({ plan: 'annual', seat_limit: 40, active: 30, reserved: 2, available: 8, expires_at: '2027-01-10T00:00:00', days_left: 13, state: 'expiring', ...over });
const northstar = { id: 1, name: 'Northstar School', institution_type: 'school', status: 'active', created_at: '2026-06-01T00:00:00', sso: 'active', teachers: 3, students: 26,
  owners: [{ membership_id: 11, user_id: 5, name: 'Meera Rao', email: 'meera@northstar.edu' }], license: licence() };
const riverside = { id: 2, name: 'Riverside Academy', institution_type: 'coaching', status: 'suspended', created_at: '2026-02-01T00:00:00', sso: null, teachers: 1, students: 4,
  owners: [], license: licence({ plan: 'pilot', seat_limit: 10, active: 5, reserved: 0, available: 5, expires_at: '2026-12-01T00:00:00', days_left: -27, state: 'expired' }) };
const directory = { summary: { schools: 2, active: 1, seats: 50, used: 35, expiring: 1, expired: 1 }, schools: [northstar, riverside] };

let calls;
function mount(handler = () => undefined) {
  calls = [];
  apiRequest.mockImplementation((path, options = {}) => {
    const body = options.body ? JSON.parse(options.body) : undefined;
    calls.push([path, options.method, body]);
    const custom = handler(path, options.method, body);
    if (custom) return custom;
    if (path.startsWith('/admin/schools?')) return Promise.resolve(directory);
    if (path === '/admin/schools/1') return Promise.resolve({ ...northstar, staff: [], activity: [{ id: 9, action: 'license_updated', detail: 'Cerbyl updated the licence: 25 → 40 seats.', created_at: '2026-12-01T00:00:00' }] });
    return Promise.resolve({});
  });
  render(<MemoryRouter><AdminSchools /></MemoryRouter>);
}

beforeEach(() => apiRequest.mockReset());

it('lists every school with owner, free seats and renewal', async () => {
  mount();
  const row = (await screen.findByText('Northstar School')).closest('tr');
  expect(within(row).getByText('meera@northstar.edu')).toBeInTheDocument();
  expect(within(row).getByText('8 free')).toBeInTheDocument();
  expect(within(row).getByText('Renewing soon')).toBeInTheDocument();
  expect(within(row).getByText(/13 days left/)).toBeInTheDocument();
  const other = screen.getByText('Riverside Academy').closest('tr');
  expect(within(other).getByText('No owner')).toBeInTheDocument();
  expect(within(other).getByText('Suspended')).toBeInTheDocument();
  expect(within(other).getByText(/Expired/)).toBeInTheDocument();
  expect(screen.getByText('Renewing in 30 days').nextSibling).toHaveTextContent('1');
});

it('searches and filters the directory on the server', async () => {
  mount();
  await screen.findByText('Northstar School');
  fireEvent.change(screen.getByLabelText(/Search by school/), { target: { value: ' meera@ ' } });
  fireEvent.click(screen.getByRole('button', { name: /Search/ }));
  await waitFor(() => expect(calls.at(-1)[0]).toBe('/admin/schools?q=meera%40&status=all'));
  fireEvent.click(screen.getByRole('button', { name: 'Expired' }));
  await waitFor(() => expect(calls.at(-1)[0]).toBe('/admin/schools?q=meera%40&status=expired'));
  expect(screen.getByRole('button', { name: 'Expired' })).toHaveAttribute('aria-pressed', 'true');
});

it('edits a licence and appoints an owner', async () => {
  mount();
  fireEvent.click(await screen.findByRole('button', { name: 'Manage Northstar School' }));
  const panel = await screen.findByRole('region', { name: 'Manage Northstar School' });
  expect(within(panel).getByLabelText(/^Seats/)).toHaveAttribute('min', '32');
  fireEvent.change(within(panel).getByLabelText(/^Seats/), { target: { value: '60' } });
  fireEvent.change(within(panel).getByLabelText('Renews on'), { target: { value: '2027-12-31' } });
  fireEvent.change(within(panel).getByLabelText(/Note for the school/), { target: { value: 'PO 88' } });
  fireEvent.click(within(panel).getByRole('button', { name: 'Save licence' }));
  await waitFor(() => expect(calls).toContainEqual(['/admin/schools/1/license', 'PUT', { seat_limit: 60, plan: 'annual', expires_at: '2027-12-31T23:59:59', note: 'PO 88' }]));
  expect(await screen.findByRole('status')).toHaveTextContent('licence was updated');

  fireEvent.change(within(panel).getByLabelText(/^Appoint an owner by email/), { target: { value: 'head@northstar.edu' } });
  fireEvent.change(within(panel).getByLabelText('Current owners'), { target: { value: 'keep' } });
  fireEvent.click(within(panel).getByRole('button', { name: 'Appoint owner' }));
  await waitFor(() => expect(calls).toContainEqual(['/admin/schools/1/owner', 'POST', { email: 'head@northstar.edu', previous_owner: 'keep' }]));
  expect(within(panel).getByText('Cerbyl updated the licence: 25 → 40 seats.')).toBeInTheDocument();
});

it('asks for confirmation before suspending a school and shows server errors', async () => {
  mount((path) => path.endsWith('/status') ? Promise.reject(Object.assign(new Error('School not found.'), { status: 404 })) : undefined);
  fireEvent.click(await screen.findByRole('button', { name: 'Manage Northstar School' }));
  const panel = await screen.findByRole('region', { name: 'Manage Northstar School' });
  fireEvent.change(within(panel).getByLabelText(/Reason/), { target: { value: 'Unpaid invoice' } });
  fireEvent.click(within(panel).getByRole('button', { name: 'Suspend school' }));
  expect(calls.some(([p]) => p.endsWith('/status'))).toBe(false);
  fireEvent.click(within(panel).getByRole('button', { name: 'Suspend now' }));
  await waitFor(() => expect(calls).toContainEqual(['/admin/schools/1/status', 'POST', { status: 'suspended', reason: 'Unpaid invoice' }]));
  expect(await screen.findByRole('alert')).toHaveTextContent('School not found.');
});

it('explains the page is for Cerbyl operators when access is refused', async () => {
  mount((path) => path.startsWith('/admin/schools?') ? Promise.reject(Object.assign(new Error('Cerbyl operator access required.'), { status: 403 })) : undefined);
  expect(await screen.findByText('Cerbyl operators only')).toBeInTheDocument();
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
});
