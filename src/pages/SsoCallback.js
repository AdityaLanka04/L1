import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ChevronLeft } from 'lucide-react';
import GeometricGrid from '../components/GeometricGrid';
import { completeSchoolSignIn, storeSchoolSession } from '../services/schoolSso';
import { safeReturnPath } from '../utils/returnPath';
import './Login.css';

const PROVIDER_ERRORS = {
  access_denied: 'Sign-in was cancelled, or your school has not given you access to Cerbyl.',
  consent_required: 'Your school admin needs to approve Cerbyl before you can sign in.',
  interaction_required: 'Your school needs you to finish signing in on its page. Try again.',
  login_required: 'Your school session ended. Try again.',
};

export default function SsoCallback() {
  const [error, setError] = useState('');
  const started = useRef(false);

  useEffect(() => {
    // Strict mode runs effects twice; the code and state are single-use.
    if (started.current) return;
    started.current = true;
    const params = new URLSearchParams(window.location.search);
    // Remove the one-time code from the address bar and history straight away.
    window.history.replaceState(null, '', '/sso/callback');
    const providerError = params.get('error');
    if (providerError) {
      setError(PROVIDER_ERRORS[providerError] || params.get('error_description') || 'Your school sign-in did not complete.');
      return;
    }
    const code = params.get('code'), state = params.get('state');
    if (!code || !state) {
      setError('This sign-in link is incomplete. Start again from the login page.');
      return;
    }
    completeSchoolSignIn({ code, state })
      .then(result => {
        storeSchoolSession(result);
        window.location.replace(safeReturnPath(result.return_to) || result.user.landing_route || '/');
      })
      .catch(err => setError(err.message));
  }, []);

  return (
    <div className="lg-page">
      <div className="lg-bg-fx" aria-hidden>
        <div className="lg-bg-wash" />
        <GeometricGrid className="lg-bg-geo" linesClassName="lg-bg-geo-lines" numsClassName="lg-bg-geo-nums" />
        <div className="lg-bg-grain" />
        <div className="lg-bg-vignette" />
      </div>
      <div className="lg-card">
        <div className="lg-card-inner lg-sso-result">
          <div className="lg-hero"><div className="lg-hero-word">cerbyl</div></div>
          {error ? (
            <>
              <h1 className="lg-sso-title">We couldn&rsquo;t sign you in</h1>
              <p role="alert" className="lg-sso-message">{error}</p>
              <Link className="lg-submit lg-sso-link" to="/login"><ChevronLeft size={16} aria-hidden="true" /> Back to sign in</Link>
            </>
          ) : (
            <div role="status" className="lg-sso-progress"><div className="lg-spinner" /><span>Signing you in with your school…</span></div>
          )}
        </div>
      </div>
    </div>
  );
}
