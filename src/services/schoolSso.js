import axios from 'axios';
import { API_URL } from '../config/api';
import { clearBackendSession } from '../utils/backendSession';
import { clearAccountSession } from '../utils/institutionSession';
import { safeReturnPath } from '../utils/returnPath';

export const SSO_EMAIL_KEY = 'cerbyl.sso.email';

const detail = (err, fallback) => {
  const value = err?.response?.data?.detail;
  return typeof value === 'string' ? value : fallback;
};

// Password and Google sign-in return this when the school requires SSO.
export const isSsoRequiredError = err => err?.response?.status === 403 && /single sign-on/i.test(detail(err, ''));

export async function discoverSchool(email) {
  const { data } = await axios.post(`${API_URL}/auth/sso/discover`, { email });
  return data;
}

/** Look up the school for this email and send the browser to its sign-in page. */
export async function beginSchoolSignIn(email, returnTo) {
  const school = await discoverSchool(email);
  if (!school.sso) return school;
  const { data } = await axios.post(`${API_URL}/auth/sso/start`, { email, return_to: safeReturnPath(returnTo) || undefined });
  try { sessionStorage.setItem(SSO_EMAIL_KEY, email); } catch { /* storage unavailable */ }
  window.location.assign(data.authorization_url);
  return { ...school, redirecting: true };
}

export async function completeSchoolSignIn({ code, state }) {
  try {
    const { data } = await axios.post(`${API_URL}/auth/sso/callback`, { code, state });
    return data;
  } catch (err) {
    throw new Error(detail(err, 'We could not finish signing you in. Start again from the login page.'));
  }
}

export function storeSchoolSession({ access_token: token, user }) {
  clearBackendSession();
  clearAccountSession();
  localStorage.setItem('token', token);
  localStorage.setItem('username', user.username || user.email);
  localStorage.setItem('userProfile', JSON.stringify({
    firstName: user.first_name || '', lastName: user.last_name || '', email: user.email,
    picture: user.picture_url || undefined, username: user.username, schoolSso: true,
  }));
  sessionStorage.setItem('justLoggedIn', 'true');
  window.dispatchEvent(new Event('auth-session-changed'));
}

export const ssoErrorMessage = (err, fallback = 'School sign-in is not available right now. Try again.') => detail(err, err?.message || fallback);
