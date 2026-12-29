import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import '@testing-library/jest-dom';
import axios from 'axios';
import Login from '../../pages/Login';
import SsoCallback from '../../pages/SsoCallback';
import SchoolSignInSettings from '../../components/SchoolSignInSettings';
import { institution } from '../../services/institutionService';

jest.mock('axios');
jest.mock('firebase/auth', () => ({ signInWithPopup: jest.fn(), signOut: jest.fn(() => Promise.resolve()) }));
jest.mock('../../firebase/config', () => ({ auth: { authStateReady: jest.fn(() => Promise.resolve()), currentUser: null }, googleProvider: {}, authPersistenceReady: Promise.resolve() }));
jest.mock('../../components/GeometricGrid', () => () => null);
jest.mock('../../components/LoadingSpinner', () => () => null);
jest.mock('../../services/institutionService', () => ({ institution: jest.fn() }));

const API = 'http://localhost:8000/api';
let assign, replace;
beforeEach(() => {
  localStorage.clear(); sessionStorage.clear();
  axios.post.mockReset(); axios.get.mockReset(); institution.mockReset();
  assign = jest.fn(); replace = jest.fn();
  delete window.location;
  window.location = { assign, replace, search: '', pathname: '/login', origin: 'http://localhost' };
  window.history.replaceState = jest.fn();
  global.alert = jest.fn();
  Object.assign(navigator, { clipboard: { writeText: jest.fn(() => Promise.resolve()) } });
});

const renderLogin = () => render(<MemoryRouter><Login /></MemoryRouter>);

describe('login page', () => {
  it('sends people to their school identity provider', async () => {
    axios.post.mockImplementation(url => Promise.resolve({ data: url.endsWith('/discover') ? { sso: true, organization_name: 'Northstar' } : { authorization_url: 'https://login.example/authorize?x=1' } }));
    renderLogin();
    fireEvent.click(screen.getByRole('button', { name: 'Sign in with your school' }));
    fireEvent.change(screen.getByLabelText('School email'), { target: { value: ' Aarav@Northstar.edu ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith('https://login.example/authorize?x=1'));
    expect(axios.post).toHaveBeenCalledWith(`${API}/auth/sso/discover`, { email: 'aarav@northstar.edu' });
    expect(axios.post).toHaveBeenCalledWith(`${API}/auth/sso/start`, { email: 'aarav@northstar.edu', return_to: undefined });
  });

  it('explains when a school has no single sign-on', async () => {
    axios.post.mockResolvedValue({ data: { sso: false } });
    renderLogin();
    fireEvent.click(screen.getByRole('button', { name: 'Sign in with your school' }));
    fireEvent.change(screen.getByLabelText('School email'), { target: { value: 'me@school.edu' } });
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
    expect(await screen.findByRole('status')).toHaveTextContent('has not set up single sign-on');
    expect(assign).not.toHaveBeenCalled();
  });

  it('opens school sign-in when the password route is blocked by the school', async () => {
    axios.post.mockRejectedValue({ response: { status: 403, data: { detail: 'Your school requires single sign-on. Choose “Sign in with your school”.' } } });
    renderLogin();
    fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'aarav@northstar.edu' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'secret' } });
    fireEvent.click(screen.getByRole('button', { name: 'Sign In' }));
    expect(await screen.findByLabelText('School email')).toHaveValue('aarav@northstar.edu');
    expect(screen.getByRole('status')).toHaveTextContent('requires single sign-on');
    expect(global.alert).not.toHaveBeenCalled();
  });
});

describe('SSO callback', () => {
  it('stores the school session and opens the landing page', async () => {
    window.location.search = '?code=abc&state=' + 's'.repeat(30);
    axios.post.mockResolvedValue({ data: { access_token: 'jwt', return_to: null, user: { username: 'aarav', email: 'aarav@northstar.edu', first_name: 'Aarav', landing_route: '/student' } } });
    render(<MemoryRouter><SsoCallback /></MemoryRouter>);
    await waitFor(() => expect(replace).toHaveBeenCalledWith('/student'));
    expect(window.history.replaceState).toHaveBeenCalledWith(null, '', '/sso/callback');
    expect(localStorage.getItem('token')).toBe('jwt');
    expect(localStorage.getItem('username')).toBe('aarav');
    expect(axios.post).toHaveBeenCalledTimes(1);
  });

  it('shows provider and server errors with a way back', async () => {
    window.location.search = '?error=access_denied';
    render(<MemoryRouter><SsoCallback /></MemoryRouter>);
    expect(await screen.findByRole('alert')).toHaveTextContent('cancelled');
    expect(screen.getByRole('link', { name: /Back to sign in/ })).toHaveAttribute('href', '/login');
    expect(axios.post).not.toHaveBeenCalled();
  });

  it('never follows an unsafe return address', async () => {
    window.location.search = '?code=abc&state=' + 's'.repeat(30);
    axios.post.mockResolvedValue({ data: { access_token: 'jwt', return_to: '//evil.example', user: { username: 'a', landing_route: '/educator' } } });
    render(<MemoryRouter><SsoCallback /></MemoryRouter>);
    await waitFor(() => expect(replace).toHaveBeenCalledWith('/educator'));
  });
});

describe('school sign-in settings', () => {
  const settings = (overrides = {}) => ({
    redirect_uri: 'https://cerbyl.com/sso/callback',
    domains: [{ id: 1, domain: 'northstar.edu', verified: false, txt_name: '_cerbyl-verification.northstar.edu', txt_value: 'cerbyl-verification=abc' }],
    sso: null, scim: { base_url: 'https://api.cerbyl.com/api/scim/v2', tokens: [] }, ...overrides,
  });
  const mount = (data) => {
    institution.mockImplementation((path, body) => Promise.resolve(body === undefined ? data : data));
    const notice = jest.fn(), error = jest.fn();
    render(<SchoolSignInSettings org="1" onNotice={notice} onError={error} />);
    return { notice, error };
  };

  it('shows DNS instructions and checks a pending domain', async () => {
    mount(settings());
    expect(await screen.findByText('_cerbyl-verification.northstar.edu')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Copy Value' }));
    await waitFor(() => expect(navigator.clipboard.writeText).toHaveBeenCalledWith('cerbyl-verification=abc'));
    fireEvent.click(screen.getByRole('button', { name: 'Check DNS' }));
    await waitFor(() => expect(institution).toHaveBeenCalledWith('/companies/1/domains/1/verify', {}));
    // SSO cannot be turned on and tokens cannot be made before a domain is verified.
    expect(screen.getByRole('button', { name: 'Create token' })).toBeDisabled();
  });

  it('saves provider settings without echoing stored fields', async () => {
    const data = settings({ domains: [{ id: 1, domain: 'northstar.edu', verified: true, verified_at: '2026-12-27T10:00:00' }],
      sso: { provider: 'microsoft', issuer: 'https://login.microsoftonline.com/t/v2.0', client_id: 'cid', has_secret: true, default_role: 'student', auto_provision: false, enforced: false, status: 'draft', linked_accounts: 0, last_login_at: null } });
    mount(data);
    const secret = await screen.findByLabelText(/Client secret/);
    expect(secret).toHaveAttribute('placeholder', 'Saved. Leave blank to keep it.');
    expect(secret).not.toBeRequired();
    fireEvent.click(screen.getByLabelText(/Require school sign-in/));
    expect(screen.getByText(/you keep password sign-in/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Save settings' }));
    await waitFor(() => expect(institution).toHaveBeenCalledWith('/companies/1/sso', { provider: 'microsoft', issuer: 'https://login.microsoftonline.com/t/v2.0', client_id: 'cid', default_role: 'student', auto_provision: false, enforced: true, client_secret: null }, 'PUT'));
    fireEvent.click(await screen.findByRole('button', { name: 'Turn on single sign-on' }));
    await waitFor(() => expect(institution).toHaveBeenCalledWith('/companies/1/sso/status', { status: 'active' }));
  });

  it('shows a new directory token once and revokes tokens after confirmation', async () => {
    const verified = settings({ domains: [{ id: 1, domain: 'northstar.edu', verified: true, verified_at: '2026-12-27T10:00:00' }],
      scim: { base_url: 'https://api.cerbyl.com/api/scim/v2', tokens: [{ id: 4, label: 'Old sync', prefix: 'scim_abcdefg', created_at: '2026-12-01T00:00:00', last_used_at: null }] } });
    institution.mockImplementation((path, body) => Promise.resolve(path.endsWith('/scim-tokens') && body ? { ...verified, token: 'scim_secret_value' } : verified));
    render(<SchoolSignInSettings org="1" onNotice={jest.fn()} onError={jest.fn()} />);
    fireEvent.change(await screen.findByLabelText('Token name'), { target: { value: 'Entra' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create token' }));
    expect(await screen.findByText('scim_secret_value')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'I’ve saved it' }));
    expect(screen.queryByText('scim_secret_value')).not.toBeInTheDocument();
    const row = screen.getByText('Old sync').closest('article');
    fireEvent.click(within(row).getByRole('button', { name: 'Revoke' }));
    fireEvent.click(within(row).getByRole('button', { name: 'Revoke token' }));
    await waitFor(() => expect(institution).toHaveBeenCalledWith('/companies/1/scim-tokens/4', {}, 'DELETE'));
  });
});
