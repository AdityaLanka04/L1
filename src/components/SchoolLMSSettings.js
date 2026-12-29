import { useEffect, useState } from 'react';
import { institution } from '../services/institutionService';

const day = value => value ? new Date(value + (String(value).endsWith('Z') ? '' : 'Z')).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : '';

/* School owner: connect Canvas once so teachers can send grades from their gradebook. */
export default function SchoolLMSSettings({ org, onNotice, onError }) {
  const [method, setMethod] = useState('teacher');
  const [settings, setSettings] = useState({});
  const callback = settings.redirect_uri;
  const [key, setKey] = useState({ client_id: '', client_secret: '' });
  useEffect(() => {
    let live = true;
    institution(`/companies/${org}/lms/oauth`).then(r => { if (live) setSettings(r); })
      .catch(e => { if (live) onError(e.message); });
    return () => { live = false; };
  }, [org]); // eslint-disable-line react-hooks/exhaustive-deps
  const [info, setInfo] = useState(null), [form, setForm] = useState({ base_url: '', token: '' }), [busy, setBusy] = useState(false), [confirm, setConfirm] = useState(false);
  useEffect(() => { let live = true; institution(`/companies/${org}/lms`).then(r => live && setInfo(r)).catch(e => live && onError(e.message)); return () => { live = false; }; }, [org]); // eslint-disable-line react-hooks/exhaustive-deps
  async function run(work, message) {
    if (busy) return; setBusy(true); onError(''); setConfirm(false);
    try { setInfo(await work()); onNotice(message); } catch (e) { onError(e.message); } finally { setBusy(false); }
  }
  if (!info) return <section className="b2b-panel"><div className="ci-tile-texture" aria-hidden="true"/><p role="status">Loading LMS settings…</p></section>;
  return <section className="b2b-panel"><div className="ci-tile-texture" aria-hidden="true"/>
    <div className="b2b-panel-head"><h2>Canvas grade sync</h2><span className={`b2b-pill${info.connected ? ' is-on' : ''}`}>{info.connected ? 'Connected' : 'Not connected'}</span></div>
    <p>Teachers send grades from their gradebook. They can review matches and link students who use a different email in Canvas.</p>
    {info.connected && <dl className="b2b-stats b2b-stats--3">
      <div><dt>Canvas</dt><dd className="b2b-stat-text">{info.base_url.replace('https://', '')}</dd></div>
      <div><dt>Connected as</dt><dd className="b2b-stat-text">{info.account_name || 'Token user'}</dd></div>
      <div><dt>Classes linked</dt><dd>{info.linked_classes}</dd></div>
    </dl>}
    <form className="b2b-form" onSubmit={e => {
      e.preventDefault();
      const teacher = method === 'teacher';
      run(async () => {
        const result = await institution(`/companies/${org}/lms${teacher ? '/oauth' : ''}`,
          teacher ? { base_url: form.base_url, ...key } : form, 'PUT');
        setForm({ base_url: '', token: '' });
        setKey({ client_id: '', client_secret: '' });
        return result;
      }, teacher ? 'Developer key saved. Teachers can sign in from their gradebooks.' : 'Canvas connected. Teachers can now link their classes from the gradebook.');
    }}>
      <h3>{info.connected ? 'Replace the connection' : 'Connect Canvas'}</h3>
      {info.connected && <p className="b2b-note">Replacing a key requires teachers to sign in again. Changing sites clears class links and student matches.</p>}
      <label>Connection method<select value={method} onChange={e => setMethod(e.target.value)}>
        <option value="teacher">Each teacher signs in (recommended)</option>
        <option value="token">Shared access token (legacy)</option>
      </select></label>
      <label>Canvas address<input required maxLength={300} value={form.base_url} onChange={e => setForm({ ...form, base_url: e.target.value })} placeholder={info.base_url || 'https://school.instructure.com'}/></label>
      {method === 'teacher' ? <>
        <p className="b2b-note">Ask your Canvas administrator for an enabled API developer key. Register this exact redirect URI in Canvas.</p>
        <label>Redirect URI<input readOnly value={callback || ''} onFocus={e => e.target.select()} /></label>
        {settings.scopes?.length > 0 && <details className="b2b-detail">
          <summary>Required Canvas permissions</summary>
          <ul>{settings.scopes.map(scope => <li key={scope}><code style={{ overflowWrap: 'anywhere' }}>{scope}</code></li>)}</ul>
        </details>}
        <div className="b2b-inline-fields">
          <label>Developer key ID<input required inputMode="numeric" pattern="[0-9]+" maxLength={32} value={key.client_id} onChange={e => setKey({ ...key, client_id: e.target.value })}/></label>
          <label>Developer key secret<input type="password" autoComplete="off" required minLength={10} maxLength={500} value={key.client_secret} onChange={e => setKey({ ...key, client_secret: e.target.value })}/></label>
        </div>
      </> : <>
        <p className="b2b-note">All teachers will share this account’s Canvas permissions. Use an account limited to the courses you intend to sync.</p>
        <label>Access token<input type="password" autoComplete="off" required minLength={10} maxLength={500} value={form.token} onChange={e => setForm({ ...form, token: e.target.value })}/></label>
      </>}
      <button disabled={busy || (method === 'teacher' && !callback)} className="ci-action ci-action--primary">{busy ? 'Saving…' : method === 'teacher' ? 'Save developer key' : 'Connect Canvas'}</button>
    </form>
    {info.connected && <p className="b2b-note">Last changed {day(info.updated_at)}. {confirm
      ? <span className="b2b-confirm"><button type="button" disabled={busy} className="ci-action ci-action--danger" onClick={() => run(() => institution(`/companies/${org}/lms`, {}, 'DELETE'), 'Canvas disconnected. Class links and matches were cleared. Existing grades are unchanged.')}>Disconnect Canvas</button><button type="button" className="ci-action" onClick={() => setConfirm(false)}>Cancel</button></span>
      : <button type="button" className="ci-action" onClick={() => setConfirm(true)}>Disconnect and clear class links</button>}</p>}
  </section>;
}

/* Teacher: link this class to a Canvas course and send its grades. */
export function ClassLMSSync({ sectionId }) {
  return <ClassSyncPanel key={sectionId} sectionId={sectionId} />;
}

function ClassSyncPanel({ sectionId }) {
  const [unsaved, setUnsaved] = useState(false);
  const [info, setInfo] = useState(null), [course, setCourse] = useState(''), [busy, setBusy] = useState(false), [error, setError] = useState(''), [notice, setNotice] = useState('');
  useEffect(() => { let live = true; setInfo(null); setError(''); setNotice(''); institution(`/educator/sections/${sectionId}/lms`).then(r => live && setInfo(r)).catch(e => live && setError(e.message)); return () => { live = false; }; }, [sectionId]);
  async function run(work, message) {
    if (busy) return; setBusy(true); setError(''); setNotice('');
    try { const r = await work(); setInfo(r); if (!r.link || (r.teacher_login && !r.account_name)) setUnsaved(false); setNotice(typeof message === 'function' ? message(r) : message); } catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  if (!info) return error ? <p role="alert" className="b2b-error">{error}</p> : null;
  if (!info.school_connected) return <details className="b2b-detail icp-lms"><summary>Send grades to Canvas</summary><p>Your school has not connected Canvas yet. Ask your school owner to connect it from the company workspace (LMS tab).</p></details>;
  const r = info.link?.last_result;
  const path = `/educator/sections/${sectionId}/lms`;
  const connect = info.teacher_login && !info.account_name;
  return <details className="b2b-detail icp-lms" open={!!info.link}>
    <summary>Send grades to Canvas{info.link ? ` · ${info.link.course_name || `course ${info.link.course_id}`}` : ''}</summary>
    {error && <p role="alert" className="b2b-error">{error}</p>}
    {notice && <p role="status" className="b2b-success">{notice}</p>}
    {info.teacher_login && <div className="b2b-bar">
      <p>{connect ? 'Sign in with your own Canvas account for this school.' : `Signed in as ${info.account_name}`}</p>
      <button type="button" className="ci-action" disabled={busy} onClick={async () => {
        setBusy(true);
        try {
          const result = await institution(path + '/oauth', {});
          if (new URL(result.url).origin !== info.base_url) throw new Error('Canvas site changed. Reload and try again.');
          window.location.assign(result.url);
        } catch (e) { setError(e.message); setBusy(false); }
      }}>{connect ? 'Sign in to Canvas' : 'Reconnect'}</button>
      {!connect && <button type="button" className="ci-action" disabled={busy} onClick={() => run(
        () => institution(path + '/oauth', {}, 'DELETE'),
        x => x.revoked ? 'Disconnected your Canvas account from this school.' : 'Disconnected locally. Remove the integration in Canvas settings too.'
      )}>Disconnect my account</button>}
    </div>}
    {connect ? null : info.link ? <>
      <p>Linked to <a href={info.link.course_url} target="_blank" rel="noreferrer">{info.link.course_name || `Canvas course ${info.link.course_id}`}</a>. Each graded Cerbyl assignment appears in Canvas as a points assignment marked &ldquo;(Cerbyl)&rdquo;. Syncing again updates the same columns.</p>
      <RosterReview key={path + info.link.course_id} path={path} setUnsaved={setUnsaved} sending={busy} />
      {r && <p className="b2b-note">Last sent {new Date(info.link.last_synced_at + 'Z').toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}: {r.grades} grades across {r.assignments} assignments.{r.unmatched.length > 0 && <> Unmatched students: {r.unmatched.join(', ')}.</>}</p>}
      <div className="b2b-bar"><button type="button" disabled={busy || unsaved} className="ci-action ci-action--primary" onClick={() => run(() => institution(`/educator/sections/${sectionId}/lms/sync`, {}), x => `Sent ${x.link.last_result.grades} grades to Canvas.`)}>{busy ? 'Sending…' : 'Send grades now'}</button>
        <button type="button" disabled={busy} className="ci-action" onClick={() => run(() => institution(`/educator/sections/${sectionId}/lms`, {}, 'DELETE'), 'Class unlinked from Canvas. Grades already sent stay in Canvas.')}>Unlink</button></div>
    </> : <form className="b2b-form b2b-form--row" onSubmit={e => { e.preventDefault(); run(() => institution(`/educator/sections/${sectionId}/lms`, { course_id: course.replace(/.*\/courses\//, '').replace(/\D.*$/, '') }, 'PUT'), x => `Linked to ${x.link.course_name || 'the Canvas course'}.`); }}>
      <label>Canvas course link or number<input required maxLength={300} value={course} onChange={e => setCourse(e.target.value)} placeholder={`${info.base_url}/courses/12345`}/></label>
      <button disabled={busy} className="ci-action ci-action--primary">Link course</button>
    </form>}
  </details>;
}


function RosterReview({ path, setUnsaved, sending }) {
  const [roster, setRoster] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  async function load(save = false) {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const rows = save ? await institution(path + '/roster', {
        course_id: roster.course_id,
        students: roster.students.map(({ student_id, external_user_id }) => ({ student_id, external_user_id })),
      }, 'PUT') : await institution(path + '/roster');
      setRoster(rows);
      setUnsaved(false);
      if (save) setNotice('Matches saved. Unmatched students will be skipped.');
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  return <div className="b2b-form">
    <button type="button" className="ci-action" disabled={busy || sending} onClick={() => load()}>{roster ? 'Reload matches' : 'Review student matches'}</button>
    {error && <p role="alert" className="b2b-error">{error}</p>}
    {notice && <p role="status" className="b2b-success">{notice}</p>}
    {roster && <>
      <p className="b2b-note">Check both identities before linking. Choose a Canvas account when the emails differ. Saved links take priority over automatic matches.</p>
      {roster.students.map(row => {
        const match = roster.canvas_students.find(person => person.id === row.matched_id);
        const stale = row.external_user_id && !roster.canvas_students.some(person => person.id === row.external_user_id);
        return <label key={row.student_id}>{row.email}
          <select disabled={busy || sending} value={row.external_user_id || ''} onChange={e => {
            const external_user_id = e.target.value || null;
            setUnsaved(true);
            setNotice('Save these changes before sending grades.');
            setRoster({ ...roster, students: roster.students.map(person => person === row ? { ...row, external_user_id, matched_id: null } : person) });
          }}>
            <option value="">{match && !row.external_user_id ? `Automatic · ${match.name} (#${match.id})` : 'Automatic matching'}</option>
            {stale && <option value={row.external_user_id}>No longer enrolled · skipped</option>}
            {roster.canvas_students.map(person => <option key={person.id} value={person.id}>{person.name} · {person.email || 'No email'} (#{person.id})</option>)}
          </select>
          {!row.matched_id && !row.external_user_id && <small>Unmatched until a unique account is found.</small>}
        </label>;
      })}
      <button type="button" disabled={busy || sending} className="ci-action" onClick={() => load(true)}>Save matches</button>
    </>}
  </div>;
}
