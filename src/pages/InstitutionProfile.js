/* THESIS: A classroom identity with only the details needed to work together.
OWN-WORLD: The same institution portal shell, panels and type scale as every B2B page.
STORY: Confirm who you are, edit your name, and see your organization and classes.
FIRST VIEWPORT: Shared rail and context bar, identity summary, then the name form. */
import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ChevronRight, Pencil } from 'lucide-react';
import InstitutionPortalShell from '../components/InstitutionPortalShell';
import useScopedAccountDraft from '../hooks/useScopedAccountDraft';
import { institution } from '../services/institutionService';
import { clearAccountSession } from '../utils/institutionSession';

const roleLabels = { student: 'Student', educator: 'Teacher', owner: 'Company owner' };

export default function InstitutionProfile({ role }) {
  const navigate = useNavigate();
  const [data, setData] = useState(null), [loading, setLoading] = useState(true), [error, setError] = useState('');
  const [saving, setSaving] = useState(false), [notice, setNotice] = useState(''), [saveError, setSaveError] = useState('');
  const [draft, setDraft] = useScopedAccountDraft('institution-profile', null);
  const firstNameRef = useRef(null);
  async function load() {
    setLoading(true); setError('');
    try { setData(await institution('/profile')); }
    catch (e) { setError(e.message); }
    finally { setLoading(false); }
  }
  useEffect(() => { load(); }, [role]);
  const values = draft || { first_name: data?.user.first_name || '', last_name: data?.user.last_name || '' };
  const dirty = Boolean(data && (values.first_name !== (data.user.first_name || '') || values.last_name !== (data.user.last_name || '')));
  const owner = data?.organizations.some(o => o.role === 'owner');
  const roleLabel = roleLabels[owner ? 'owner' : role];
  const dashboard = data?.dashboard_route || `/${role}`;
  const name = data?.user.display_name || 'Your profile';
  const initials = data ? [data.user.first_name, data.user.last_name].filter(Boolean).map(n => n[0]).join('').toUpperCase() || data.user.username[0].toUpperCase() : '—';
  function editName() {
    document.getElementById('b2bp-identity')?.scrollIntoView({ block: 'start', behavior: 'auto' });
    firstNameRef.current?.focus({ preventScroll: true });
  }
  async function save(event) {
    event.preventDefault();
    if (saving || !dirty) return;
    setSaving(true); setSaveError(''); setNotice('');
    try {
      const updated = await institution('/profile', { first_name: values.first_name.trim(), last_name: values.last_name.trim() }, 'PATCH');
      setData(updated); setDraft(null); clearAccountSession(); setNotice('Profile saved. Your name is updated across your classroom.');
    } catch (e) { setSaveError(e.message); }
    finally { setSaving(false); }
  }
  const subtitle = role === 'student' ? 'Your name, classroom access, and enrolled classes.' : owner ? 'Your identity and the organizations you manage.' : 'Your name, organization access, and teaching assignments.';

  return <InstitutionPortalShell role={role} active={`/${role}/profile`} dashboardTo={dashboard}
    company={data?.organizations[0]?.name || 'Classroom profile'} title={name} subtitle={subtitle}
    user={data?.user} actions={data && <button className="ci-action" onClick={editName}><Pencil size={14} aria-hidden="true"/>Edit name</button>}>
    {loading && <p role="status" className="b2b-empty">Loading your classroom profile…</p>}
    {error && <section className="b2b-panel"><h2>Profile unavailable</h2><p role="alert">{error}</p><button className="ci-action ci-action--primary" onClick={load}>Try again</button></section>}
    {data && <>
      <section className="b2b-panel" id="b2bp-overview" tabIndex={-1} aria-label="Classroom account summary">
        <div className="b2b-identity">
          <div className="b2b-avatar" aria-label={`${name}'s profile picture`}>{data.user.picture_url ? <img src={data.user.picture_url} alt="" referrerPolicy="no-referrer"/> : <span>{initials}</span>}</div>
          <div className="b2b-identity-copy"><strong>{name}</strong><small>{data.user.email || data.user.username}</small></div>
          <span className="b2b-badge">{roleLabel}</span>
        </div>
        <dl className="b2b-stats b2b-stats--3">
          <div><dt>Account role</dt><dd className="b2b-stat-text">{roleLabel}</dd></div>
          <div><dt>Organizations</dt><dd>{data.organizations.length}</dd></div>
          <div><dt>{role === 'student' ? 'Enrolled classes' : 'Teaching classes'}</dt><dd>{data.classes.length}</dd></div>
        </dl>
      </section>
      <div className="b2b-grid-2">
        <section className="b2b-panel" id="b2bp-identity" tabIndex={-1}>
          <div className="b2b-panel-head"><h2>Profile details</h2>{dirty && <span className="b2b-badge">Unsaved changes</span>}</div>
          <form className="b2b-form b2b-form--full" onSubmit={save}>
            <div className="b2b-inline-fields">
              <label><span>First name</span><input ref={firstNameRef} required maxLength={50} autoComplete="given-name" disabled={saving} value={values.first_name} onChange={e => { setDraft({ ...values, first_name: e.target.value }); setNotice(''); }}/></label>
              <label><span>Last name</span><input maxLength={50} autoComplete="family-name" disabled={saving} value={values.last_name} onChange={e => { setDraft({ ...values, last_name: e.target.value }); setNotice(''); }}/></label>
              <label><span>Username</span><input readOnly value={data.user.username} autoComplete="username"/></label>
              <label><span>Sign-in email</span><input readOnly value={data.user.email || ''} autoComplete="email"/></label>
            </div>
            <p className="b2b-note">Your name appears on classwork and messages. Your sign-in details and organization role are managed separately.</p>
            {saveError && <p className="b2b-error" role="alert">{saveError}</p>}{notice && <p className="b2b-success" role="status">{notice}</p>}
            <div className="b2b-bar"><button className="ci-action ci-action--primary" disabled={saving || !dirty || !values.first_name.trim()}>{saving ? 'Saving…' : 'Save changes'}</button><button className="ci-action" type="button" disabled={saving || !dirty} onClick={() => { setDraft(null); setSaveError(''); setNotice(''); }}>Discard changes</button></div>
          </form>
        </section>
        <section className="b2b-panel" id="b2bp-organizations" tabIndex={-1}>
          <div className="b2b-panel-head"><h2>Organizations & access</h2></div>
          {data.organizations.map(org => <article className="b2b-row b2b-row-header" key={org.id}><div><h3>{org.name}</h3><small>{roleLabels[org.role]} · Active membership</small></div>{org.role === 'owner' && <button className="ci-action" onClick={() => navigate('/company')}>Manage organization <ChevronRight size={14} aria-hidden="true"/></button>}</article>)}
          {!data.organizations.length && <p className="b2b-note">No active organization membership. Accept an invitation to connect your classroom account.</p>}
          <p className="b2b-note">Roles and class access are managed by your company owner.</p>
          <button className="b2b-task-link" onClick={() => navigate('/join-company')}>Accept an invitation <ChevronRight size={14} aria-hidden="true"/></button>
        </section>
      </div>
      <section className="b2b-panel" id="b2bp-classes" tabIndex={-1}>
        <div className="b2b-panel-head"><h2>{role === 'student' ? 'My classes' : 'Teaching assignments'}</h2></div>
        {data.classes.map(course => <article className="b2b-row b2b-row-header" key={course.id}><div><h3>{course.title}</h3><small>{course.code} · {course.cohort} · {course.organization}<br/>{role === 'student' ? `Teacher: ${course.instructor}` : 'You teach this class'}{course.schedule ? ` · ${course.schedule}` : ''}</small></div><button className="ci-action" onClick={() => navigate(`/${role}/learning?section=${course.id}&view=Lessons`)}>{role === 'student' ? 'Open classwork' : 'Open learning studio'}<ChevronRight size={14} aria-hidden="true"/></button></article>)}
        {!data.classes.length && <p className="b2b-note">No active classes assigned. {owner ? 'Assign teaching responsibilities from your company workspace.' : 'Ask your company owner to check your class access.'}</p>}
      </section>
    </>}
  </InstitutionPortalShell>;
}
