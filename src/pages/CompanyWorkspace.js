import CentreReport from '../components/CentreReport';
import { useEffect, useState } from 'react';
import CompanyClasses from '../components/CompanyClasses';
import InstitutionPortalShell from '../components/InstitutionPortalShell';
import { institution, parseRoster } from '../services/institutionService';
import { clearAccountSession } from '../utils/institutionSession';

export default function CompanyWorkspace() {
  const [companies, setCompanies] = useState([]), [org, setOrg] = useState(''), [data, setData] = useState(null);
  const [tab, setTab] = useState('Classes'), [error, setError] = useState(''), [busy, setBusy] = useState(false), [loading, setLoading] = useState(true), [notice, setNotice] = useState('');
  const [name, setName] = useState(''), [kind, setKind] = useState('coaching');

  const [email, setEmail] = useState(''), [inviteRole, setInviteRole] = useState('student'), [section, setSection] = useState(''), [roster, setRoster] = useState([]), [links, setLinks] = useState([]);

  async function loadCompanies() { setLoading(true); try { const rows = await institution('/companies'); setCompanies(rows); setOrg(current => current || String(rows.find(r => r.role === 'owner')?.id || '')); } catch(e) { setError(e.message); } finally { setLoading(false); } }
  async function loadOrg() { if (!org) return; const result = await institution(`/companies/${org}`); setData(result); }
  useEffect(() => { loadCompanies(); }, []);
  useEffect(() => { let active = true; setData(null); setError(''); setLinks([]); setRoster([]); setEmail(''); setInviteRole('student'); setTab('Classes'); setSection(''); if (org) institution(`/companies/${org}`).then(r => active && setData(r)).catch(e => active && setError(e.message)); return () => { active = false; }; }, [org]);
  async function act(work, message) { if (busy) return; setBusy(true); setError(''); setNotice(''); try { await work(); if (org) await loadOrg(); setNotice(message); } catch(e) { setError(e.message); } finally { setBusy(false); } }
  const owners = companies.filter(c => c.role === 'owner');
  return <InstitutionPortalShell role="company" active="/company" company={data?.name || 'Company workspace'} title={tab === 'Report' ? 'Centre report' : 'Classes'} subtitle={tab === 'Report' ? 'Compare active classes and see where students need help.' : 'Create a class, choose its teacher and add students.'}>
    {error && <p role="alert" className="b2b-error">{error} <button className="ci-action" onClick={() => act(async () => { await loadCompanies(); if(org) await loadOrg(); }, 'Workspace refreshed.')}>Retry</button></p>}
    {notice && <p role="status" className="b2b-success">{notice}</p>}
    {loading && <p role="status">Loading your workspaces…</p>}
    {owners.length > 1 && <label className="b2b-field">Company<select disabled={busy} value={org} onChange={e => setOrg(e.target.value)}>{owners.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>}
    {!loading && !owners.length && <section className="b2b-panel"><div className="ci-tile-texture" aria-hidden="true"/><h2>Start with one cohort</h2><p>Create a company workspace, then add an instructor and invite your students. A new pilot has 25 seats for 30 days; it does not include a personal AI subscription.</p></section>}
    {data && <>
      <div className="b2b-bar">
        <button className="ci-action" onClick={() => setTab(tab === 'Classes' ? 'Invitations' : 'Classes')}>
          {tab === 'Classes' ? 'Invite teachers or students' : 'Back to classes'}
        </button>
        {tab === 'Classes' && <button className="ci-action" onClick={() => setTab('Report')}>Centre report</button>}
      </div>
      {tab === 'Report' && <CentreReport key={org} org={org} />}
      {tab === 'Classes' && <CompanyClasses key={org} data={data} busy={busy} act={act} />}
      {tab === 'Invitations' && <section className="b2b-panel"><div className="ci-tile-texture" aria-hidden="true"/><h2>Invite your people</h2><p>Links are valid for seven days and work only with the invited email address. Copy and share them yourself; Cerbyl does not email these links automatically.</p><form className="b2b-form" onSubmit={e=>{e.preventDefault();act(async()=>{const result=await institution(`/companies/${org}/invitations`,{entries:(roster.length?roster:[email]).map(email=>({email,role:inviteRole,section_id:inviteRole==='student'&&section?Number(section):null}))});setLinks(result.invitations);setEmail('');setRoster([]);},'Invitation links created. Copy them below before leaving this company.');}}>
        <div className="b2b-inline-fields"><label>Role<select value={inviteRole} onChange={e=>setInviteRole(e.target.value)}><option value="student">Student</option><option value="educator">Teacher</option></select></label>{inviteRole==='student'&&<label>Class<select value={section} onChange={e=>setSection(e.target.value)}><option value="">Assign later</option>{data.sections.filter(s=>s.status==='active').map(s=><option key={s.id} value={s.id}>{s.code} · {s.name}</option>)}</select></label>}</div>
        <label>Email<input type="email" required={!roster.length} disabled={!!roster.length} value={email} onChange={e=>setEmail(e.target.value)} placeholder="name@example.com"/></label><label>Or import a roster CSV<input type="file" accept=".csv,text/csv" onChange={async e=>{try {const file=e.target.files[0];if(!file)return;if(file.size>100000)throw new Error('Roster files must be smaller than 100 KB.');setRoster(parseRoster(await file.text()));setError('');}catch(err){setRoster([]);setError(err.message);}}}/><small>One column named email, followed by one address per row. Maximum 200 rows.</small></label>{roster.length>0&&<p>{roster.length} addresses ready. <button type="button" className="ci-action" onClick={()=>setRoster([])}>Clear import</button></p>}<button disabled={busy} className="ci-action ci-action--primary">{busy?'Creating…':`Create invitations for ${data.name}`}</button></form>
        {links.map(l=><div className="b2b-row" key={l.email}><strong>{l.email}</strong><p className="b2b-source">{window.location.origin+l.path}</p><button className="ci-action" onClick={async()=>{try{await navigator.clipboard.writeText(window.location.origin+l.path);setNotice('Invitation link copied.');}catch{setError('Copy the visible invitation link manually.');}}}>Copy invitation</button></div>)}
        <h3>Invitation history</h3>{data.invitations.map(i=><div className="b2b-row b2b-row-header" key={i.id}><div>{i.email}<small> · {i.role} · {i.status}</small></div>{i.status==='pending'&&<button disabled={busy} className="ci-action" onClick={()=>act(()=>institution(`/companies/${org}/invitations/${i.id}`,{},'DELETE'),'Invitation revoked.')}>Revoke</button>}</div>)}</section>}
    </>}
    {!loading&&!owners.length&&<details className="b2b-panel" open={!owners.length}><summary className="b2b-link">Create a company workspace</summary><form className="b2b-form" onSubmit={e=>{e.preventDefault();act(async()=>{const result=await institution('/companies',{name,institution_type:kind});clearAccountSession();await loadCompanies();setOrg(String(result.id));setName('');},'Company created. Set up your first class.');}}><label>Company or learning centre name<input required minLength={3} maxLength={160} value={name} onChange={e=>setName(e.target.value)}/></label><label>Organisation type<select value={kind} onChange={e=>setKind(e.target.value)}>{['coaching','training','school','university','company'].map(k=><option key={k}>{k}</option>)}</select></label><button disabled={busy} className="ci-action ci-action--primary">Create workspace</button></form></details>}
  </InstitutionPortalShell>;
}
