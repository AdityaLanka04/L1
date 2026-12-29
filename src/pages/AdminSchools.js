import { useCallback, useEffect, useState } from 'react';
import { Search } from 'lucide-react';
import InstitutionPortalShell from '../components/InstitutionPortalShell';
import { apiRequest } from '../config/api';

const admin = (path, body, method = 'POST') => apiRequest(`/admin/schools${path}`, body === undefined ? {} : { method, body: JSON.stringify(body) });

const FILTERS = [['all', 'All schools'], ['expiring', 'Renewing soon'], ['expired', 'Expired'], ['full', 'Out of seats'], ['suspended', 'Suspended']];
const STATE_LABEL = { active: 'Licensed', expiring: 'Renewing soon', expired: 'Expired', full: 'Out of seats', unconfigured: 'No licence' };
const PLAN_LABEL = { pilot: 'Pilot', cohort: 'Cohort', annual: 'Annual', unconfigured: 'None' };
const TYPE_LABEL = { coaching: 'Coaching centre', training: 'Training provider', school: 'School', university: 'University', company: 'Company' };

const day = value => value ? new Date(value).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : '—';
const isoDay = value => value ? String(value).slice(0, 10) : '';
const renewal = l => {
  if (!l.expires_at) return 'No renewal date';
  if (l.days_left < 0) return `Expired ${day(l.expires_at)}`;
  if (l.days_left === 0) return 'Ends today';
  return `${day(l.expires_at)} · ${l.days_left} ${l.days_left === 1 ? 'day' : 'days'} left`;
};

function SchoolPanel({ school, busy, act, onClose }) {
  const l = school.license;
  const [licence, setLicence] = useState({ seat_limit: l.seat_limit || 25, plan: l.plan === 'unconfigured' ? 'pilot' : l.plan, expires_at: isoDay(l.expires_at), note: '' });
  const [owner, setOwner] = useState({ email: '', previous_owner: 'educator' });
  const [reason, setReason] = useState('');
  const [confirmStatus, setConfirmStatus] = useState(false);
  useEffect(() => {
    setLicence({ seat_limit: l.seat_limit || 25, plan: l.plan === 'unconfigured' ? 'pilot' : l.plan, expires_at: isoDay(l.expires_at), note: '' });
    setOwner({ email: '', previous_owner: 'educator' }); setReason(''); setConfirmStatus(false);
  }, [school.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const minSeats = l.active + l.reserved;
  const suspended = school.status === 'suspended';
  return <section className="b2b-panel ops-detail" aria-label={`Manage ${school.name}`}><div className="ci-tile-texture" aria-hidden="true"/>
    <div className="b2b-panel-head"><div><h2>{school.name}</h2><small className="b2b-note">{TYPE_LABEL[school.institution_type] || school.institution_type} · Created {day(school.created_at)}{school.sso ? ` · School sign-in ${school.sso === 'active' ? 'on' : school.sso}` : ''}</small></div><button type="button" className="ci-action" onClick={onClose}>Close</button></div>
    <dl className="b2b-stats">
      <div><dt>In use</dt><dd>{l.active}<small> of {l.seat_limit}</small></dd></div>
      <div><dt>Pending invitations</dt><dd>{l.reserved}</dd></div>
      <div><dt>Seats free</dt><dd>{l.available}</dd></div>
      <div><dt>Renewal</dt><dd className="b2b-stat-text">{l.expires_at ? day(l.expires_at) : '—'}</dd></div>
    </dl>

    <h3>Licence</h3>
    <form className="b2b-form" onSubmit={e => { e.preventDefault(); act(() => admin(`/${school.id}/license`, { ...licence, seat_limit: Number(licence.seat_limit), expires_at: `${licence.expires_at}T23:59:59` }, 'PUT'), `${school.name}'s licence was updated. The owner can see the change in their activity log.`); }}>
      <div className="b2b-inline-fields">
        <label>Seats<input type="number" required min={Math.max(1, minSeats)} max={100000} value={licence.seat_limit} onChange={e => setLicence({ ...licence, seat_limit: e.target.value })}/><small>At least {minSeats}: people and pending invitations already hold seats.</small></label>
        <label>Plan<select value={licence.plan} onChange={e => setLicence({ ...licence, plan: e.target.value })}><option value="pilot">Pilot</option><option value="cohort">Cohort</option><option value="annual">Annual</option></select></label>
      </div>
      <div className="b2b-inline-fields">
        <label>Renews on<input type="date" required value={licence.expires_at} onChange={e => setLicence({ ...licence, expires_at: e.target.value })}/></label>
        <label>Note for the school's log (optional)<input maxLength={300} value={licence.note} onChange={e => setLicence({ ...licence, note: e.target.value })} placeholder="Invoice 2207 paid"/></label>
      </div>
      <button disabled={busy} className="ci-action ci-action--primary">Save licence</button>
    </form>

    {school.payments?.length > 0 && <details className="b2b-detail"><summary>Online payments ({school.payments.length})</summary><ul className="b2b-people">{school.payments.map(p => <li key={p.id}><span className="b2b-person"><strong>{(p.amount_minor / 100).toLocaleString(undefined, { minimumFractionDigits: 2 })} {p.currency.toUpperCase()} · {p.seats} seats, {p.months} months</strong><small>Paid {day(p.paid_at)} · licence to {day(p.license_expires_at)}</small></span></li>)}</ul></details>}

    <h3>Owner</h3>
    <ul className="b2b-people">{school.owners.map(o => <li key={o.membership_id}><span className="b2b-person"><strong>{o.name}</strong><small>{o.email}</small></span><span className="b2b-badge">Owner</span></li>)}</ul>
    {!school.owners.length && <p className="b2b-empty">This school has no active owner. Appoint one so someone can manage it.</p>}
    <form className="b2b-form" onSubmit={e => { e.preventDefault(); act(async () => { await admin(`/${school.id}/owner`, owner); setOwner({ email: '', previous_owner: 'educator' }); }, `${owner.email} now owns ${school.name}.`); }}>
      <div className="b2b-inline-fields">
        <label>Appoint an owner by email<input type="email" required maxLength={100} value={owner.email} onChange={e => setOwner({ ...owner, email: e.target.value })} placeholder="principal@school.edu"/><small>They need a Cerbyl staff account first.</small></label>
        <label>Current owners<select value={owner.previous_owner} onChange={e => setOwner({ ...owner, previous_owner: e.target.value })}><option value="educator">Become teachers</option><option value="keep">Stay as owners</option></select></label>
      </div>
      <button disabled={busy} className="ci-action ci-action--primary">Appoint owner</button>
    </form>

    <h3>Access</h3>
    <p>{suspended ? 'This school is suspended. Its people cannot open the workspace, and nothing has been deleted.' : 'Suspending hides the workspace from everyone in it and stops school sign-in. Records stay intact and can be restored.'}</p>
    <form className="b2b-form b2b-form--row" onSubmit={e => { e.preventDefault(); if (!confirmStatus) { setConfirmStatus(true); return; } act(async () => { await admin(`/${school.id}/status`, { status: suspended ? 'active' : 'suspended', reason }); setReason(''); setConfirmStatus(false); }, suspended ? `${school.name} is active again.` : `${school.name} is suspended.`); }}>
      <label>Reason (shown in the school's log)<input required minLength={3} maxLength={300} value={reason} onChange={e => { setReason(e.target.value); setConfirmStatus(false); }} placeholder={suspended ? 'Invoice settled' : 'Unpaid invoice'}/></label>
      {confirmStatus
        ? <span className="b2b-confirm"><button disabled={busy} className={`ci-action ${suspended ? 'ci-action--primary' : 'ci-action--danger'}`}>{suspended ? 'Restore school' : 'Suspend now'}</button><button type="button" className="ci-action" onClick={() => setConfirmStatus(false)}>Cancel</button></span>
        : <button disabled={busy} className="ci-action">{suspended ? 'Restore access' : 'Suspend school'}</button>}
    </form>

    {school.activity?.length > 0 && <details className="b2b-detail"><summary>Recent activity ({school.activity.length})</summary><ul className="b2b-people">{school.activity.map(a => <li key={a.id}><span className="b2b-person"><strong>{a.detail}</strong><small>{a.action.replaceAll('_', ' ')} · {day(a.created_at)}</small></span></li>)}</ul></details>}
  </section>;
}

export default function AdminSchools() {
  const [data, setData] = useState(null), [query, setQuery] = useState(''), [search, setSearch] = useState(''), [filter, setFilter] = useState('all');
  const [selected, setSelected] = useState(null), [error, setError] = useState(''), [notice, setNotice] = useState(''), [busy, setBusy] = useState(false), [denied, setDenied] = useState(false);
  const load = useCallback(async () => {
    const params = new URLSearchParams({ q: search, status: filter });
    setData(await admin(`?${params}`));
  }, [search, filter]);
  useEffect(() => {
    let live = true;
    setError('');
    load().catch(e => { if (!live) return; if (e.status === 403) setDenied(true); else setError(e.message); });
    return () => { live = false; };
  }, [load]);
  async function open(id) {
    setError(''); setNotice('');
    try {
      setSelected(await admin(`/${id}`));
      requestAnimationFrame(() => document.querySelector('.ops-detail')?.scrollIntoView?.({ behavior: 'smooth', block: 'start' }));
    } catch (e) { setError(e.message); }
  }
  async function act(work, message) {
    if (busy) return; setBusy(true); setError(''); setNotice('');
    try { await work(); await load(); if (selected) setSelected(await admin(`/${selected.id}`)); setNotice(message); }
    catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  const s = data?.summary;
  return <InstitutionPortalShell role="platform" active="/admin/schools" company="All schools" title="Schools" subtitle="Every school on Cerbyl, with its owner, seats and renewal date in one place.">
    {denied ? <section className="b2b-panel"><div className="ci-tile-texture" aria-hidden="true"/><h2>Cerbyl operators only</h2><p>This directory is for the Cerbyl team. School owners manage their own school from the company workspace.</p></section> : <>
    {error && <p role="alert" className="b2b-error">{error}</p>}
    {notice && <p role="status" className="b2b-success">{notice}</p>}
    {!data && !error && <p role="status">Loading schools…</p>}
    {s && <section className="b2b-panel"><div className="ci-tile-texture" aria-hidden="true"/>
      <dl className="b2b-stats">
        <div><dt>Schools</dt><dd>{s.schools}<small> · {s.active} active</small></dd></div>
        <div><dt>Seats in use</dt><dd>{s.used}<small> of {s.seats}</small></dd></div>
        <div><dt>Renewing in 30 days</dt><dd>{s.expiring}</dd></div>
        <div><dt>Expired</dt><dd>{s.expired}</dd></div>
      </dl>
    </section>}
    {selected && <SchoolPanel school={selected} busy={busy} act={act} onClose={() => setSelected(null)} />}
    {data && <section className="b2b-panel"><div className="ci-tile-texture" aria-hidden="true"/>
      <div className="b2b-panel-head"><h2>Directory</h2><span className="b2b-badge">{data.schools.length} shown</span></div>
      <form className="b2b-form b2b-form--row ops-search" role="search" onSubmit={e => { e.preventDefault(); setSearch(query.trim()); }}>
        <label>Search by school or owner email<input type="search" maxLength={120} value={query} onChange={e => { setQuery(e.target.value); if (!e.target.value) setSearch(''); }} placeholder="Northstar or principal@…"/></label>
        <button className="ci-action ci-action--primary"><Search size={14} aria-hidden="true"/> Search</button>
      </form>
      <nav className="b2b-tabs" aria-label="Filter schools">{FILTERS.map(([key, label]) => <button key={key} type="button" className="ci-action" aria-pressed={filter === key} onClick={() => setFilter(key)}>{label}</button>)}</nav>
      {!data.schools.length && <p className="b2b-empty">No schools match. Try another search or filter.</p>}
      {data.schools.length > 0 && <div className="b2b-table ops-table"><table>
        <thead><tr><th scope="col">School</th><th scope="col">Owner</th><th scope="col">Seats</th><th scope="col">Licence</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{data.schools.map(r => <tr key={r.id} className={selected?.id === r.id ? 'is-selected' : ''}>
          <td data-label="School"><strong>{r.name}</strong><small>{r.teachers} {r.teachers === 1 ? 'teacher' : 'teachers'} · {r.students} {r.students === 1 ? 'student' : 'students'}</small></td>
          <td data-label="Owner">{r.owners.length ? r.owners.map(o => <span key={o.membership_id} className="ops-owner">{o.name}<small>{o.email}</small></span>) : <span className="ops-warn">No owner</span>}</td>
          <td data-label="Seats"><strong>{r.license.available} free</strong><small>{r.license.active} used · {r.license.reserved} pending · {r.license.seat_limit} total</small></td>
          <td data-label="Licence"><span className={`b2b-pill ops-state ops-state--${r.status === 'suspended' ? 'suspended' : r.license.state}`}>{r.status === 'suspended' ? 'Suspended' : STATE_LABEL[r.license.state]}</span><small>{PLAN_LABEL[r.license.plan] || r.license.plan} · {renewal(r.license)}</small></td>
          <td><button type="button" className="ci-action" onClick={() => open(r.id)} aria-label={`Manage ${r.name}`}>Manage</button></td>
        </tr>)}</tbody>
      </table></div>}
    </section>}
    </>}
  </InstitutionPortalShell>;
}
