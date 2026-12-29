import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { institution } from '../services/institutionService';

export default function CanvasCallback() {
  const navigate = useNavigate();
  const [error, setError] = useState('');
  const started = useRef(false);
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const query = new URLSearchParams(window.location.search);
    const code = query.get('code');
    const state = query.get('state');
    window.history.replaceState(window.history.state, '', '/canvas/callback');
    if (!code || !state) {
      setError('Canvas sign-in was cancelled. Return to your gradebook to try again.');
      return;
    }
    institution('/educator/canvas/callback', { code, state })
      .then(r => navigate('/educator/gradebook?section=' + r.section_id, { replace: true }))
      .catch(e => setError(e.message || 'Could not connect Canvas.'));
  }, [navigate]);
  return <main className="ci-root ci-state-page">
    <div className="ci-state-panel">
      <h1>Canvas sign-in</h1>
      {error ? <><p role="alert">{error}</p><Link className="ci-action" to="/educator/gradebook">Back to gradebook</Link></>
        : <p role="status">Connecting your Canvas account…</p>}
    </div>
  </main>;
}
