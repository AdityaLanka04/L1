import { useEffect, useState } from 'react';
import { institution } from '../services/institutionService';

const day = value => value ? new Date(value + (String(value).endsWith('Z') ? '' : 'Z')).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : '';

/* School owner: connect Canvas once so teachers can send grades from their gradebook. */
export default function SchoolLMSSettings({ org, onNotice, onError }) {
  const [info, setInfo] = useState(null), [form, setForm] = useState({ base_url: '', token: '' }), [busy, setBusy] = useState(false), [confirm, setConfirm] = useState(false);
  useEffect(() => { let live = true; institution(`/companies/${org}/lms`).then(r => live && setInfo(r)).catch(e => live && onError(e.message)); return () => { live = false; }; }, [org]); // eslint-disable-line react-hooks/exhaustive-deps
  async function run(work, message) {
    if (busy) return; setBusy(true); onError(''); setConfirm(false);
    try { setInfo(await work()); onNotice(message); } catch (e) { onError(e.message); } finally { setBusy(false); }
  }
  if (!info) return <section className="b2b-panel"><div className="ci-tile-texture" aria-hidden="true"/><p role="status">Loading LMS settings…</p></section>;
  return <section className="b2b-panel"><div className="ci-tile-texture" aria-hidden="true"/>
    <div className="b2b-panel-head"><h2>Canvas grade sync</h2><span className={`b2b-pill${info.connected ? ' is-on' : ''}`}>{info.connected ? 'Connected' : 'Not connected'}</span></div>
    <p>Connect your school&rsquo;s Canvas so teachers can send Cerbyl grades to their Canvas course from the gradebook. Students are matched by email; scores are only ever sent, never read back.</p>
    {info.connected && <dl className="b2b-stats b2b-stats--3">
      <div><dt>Canvas</dt><dd className="b2b-stat-text">{info.base_url.replace('https://', '')}</dd></div>
      <div><dt>Connected as</dt><dd className="b2b-stat-text">{info.account_name || 'Token user'}</dd></div>
      <div><dt>Classes linked</dt><dd>{info.linked_classes}</dd></div>
    </dl>}
    <form className="b2b-form" onSubmit={e => { e.preventDefault(); run(async () => { const r = await institution(`/companies/${org}/lms`, form, 'PUT'); setForm({ base_url: '', token: '' }); return r; }, 'Canvas connected. Teachers can now link their classes from the gradebook.'); }}>
      <h3>{info.connected ? 'Replace the connection' : 'Connect Canvas'}</h3>
      <ol className="b2b-setup"><li>In Canvas, open <strong>Account › Settings › Approved integrations › New access token</strong>, ideally on an admin or sub-account user who can manage the school&rsquo;s courses.</li><li>Paste the token and your Canvas address below. Cerbyl checks it with Canvas, stores it encrypted and never shows it again.</li></ol>
      <div className="b2b-inline-fields">
        <label>Canvas address<input required maxLength={300} value={form.base_url} onChange={e => setForm({ ...form, base_url: e.target.value })} placeholder={info.base_url || 'https://school.instructure.com'}/></label>
        <label>Access token<input type="password" autoComplete="off" required minLength={10} maxLength={500} value={form.token} onChange={e => setForm({ ...form, token: e.target.value })}/></label>
      </div>
      <button disabled={busy} className="ci-action ci-action--primary">{busy ? 'Checking with Canvas…' : info.connected ? 'Replace connection' : 'Connect Canvas'}</button>
    </form>
    {info.connected && <p className="b2b-note">Last changed {day(info.updated_at)}. {confirm
      ? <span className="b2b-confirm"><button type="button" disabled={busy} className="ci-action ci-action--danger" onClick={() => run(() => institution(`/companies/${org}/lms`, {}, 'DELETE'), 'Canvas disconnected. Grades stay in Cerbyl; class links are kept for later.')}>Disconnect Canvas</button><button type="button" className="ci-action" onClick={() => setConfirm(false)}>Cancel</button></span>
      : <button type="button" className="ci-action" onClick={() => setConfirm(true)}>Disconnect</button>}</p>}
  </section>;
}

/* Teacher: link this class to a Canvas course and send its grades. */
export function ClassLMSSync({ sectionId }) {
  const [info, setInfo] = useState(null), [course, setCourse] = useState(''), [busy, setBusy] = useState(false), [error, setError] = useState(''), [notice, setNotice] = useState('');
  useEffect(() => { let live = true; setInfo(null); setError(''); setNotice(''); institution(`/educator/sections/${sectionId}/lms`).then(r => live && setInfo(r)).catch(e => live && setError(e.message)); return () => { live = false; }; }, [sectionId]);
  async function run(work, message) {
    if (busy) return; setBusy(true); setError(''); setNotice('');
    try { const r = await work(); setInfo(r); setNotice(typeof message === 'function' ? message(r) : message); } catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  if (!info) return error ? <p role="alert" className="b2b-error">{error}</p> : null;
  if (!info.school_connected) return <details className="b2b-detail icp-lms"><summary>Send grades to Canvas</summary><p>Your school has not connected Canvas yet. Ask your school owner to connect it from the company workspace (LMS tab).</p></details>;
  const r = info.link?.last_result;
  return <details className="b2b-detail icp-lms" open={!!info.link}>
    <summary>Send grades to Canvas{info.link ? ` · ${info.link.course_name || `course ${info.link.course_id}`}` : ''}</summary>
    {error && <p role="alert" className="b2b-error">{error}</p>}
    {notice && <p role="status" className="b2b-success">{notice}</p>}
    {info.link ? <>
      <p>Linked to <a href={info.link.course_url} target="_blank" rel="noreferrer">{info.link.course_name || `Canvas course ${info.link.course_id}`}</a>. Each graded Cerbyl assignment appears in Canvas as a points assignment marked &ldquo;(Cerbyl)&rdquo;; syncing again updates the same columns.</p>
      {r && <p className="b2b-note">Last sent {new Date(info.link.last_synced_at + 'Z').toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}: {r.grades} grades across {r.assignments} assignments.{r.unmatched.length > 0 && <> Not in the Canvas course: {r.unmatched.join(', ')}.</>}</p>}
      <div className="b2b-bar"><button type="button" disabled={busy} className="ci-action ci-action--primary" onClick={() => run(() => institution(`/educator/sections/${sectionId}/lms/sync`, {}), x => `Sent ${x.link.last_result.grades} grades to Canvas.`)}>{busy ? 'Sending…' : 'Send grades now'}</button>
        <button type="button" disabled={busy} className="ci-action" onClick={() => run(() => institution(`/educator/sections/${sectionId}/lms`, {}, 'DELETE'), 'Class unlinked from Canvas. Grades already sent stay in Canvas.')}>Unlink</button></div>
    </> : <form className="b2b-form b2b-form--row" onSubmit={e => { e.preventDefault(); run(() => institution(`/educator/sections/${sectionId}/lms`, { course_id: course.replace(/.*\/courses\//, '').replace(/\D.*$/, '') }, 'PUT'), x => `Linked to ${x.link.course_name || 'the Canvas course'}.`); }}>
      <label>Canvas course link or number<input required maxLength={300} value={course} onChange={e => setCourse(e.target.value)} placeholder={`${info.base_url}/courses/12345`}/></label>
      <button disabled={busy} className="ci-action ci-action--primary">Link course</button>
    </form>}
  </details>;
}
