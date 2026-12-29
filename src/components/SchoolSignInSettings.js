import { useCallback, useEffect, useState } from 'react';
import { Copy, ShieldCheck } from 'lucide-react';
import { institution } from '../services/institutionService';

const PROVIDERS = {
  microsoft: {
    label: 'Microsoft Entra ID', issuer: 'https://login.microsoftonline.com/<tenant-id>/v2.0',
    steps: ['In the Entra admin centre, open App registrations and choose New registration.', 'Add the redirect URI below as a Web platform redirect.', 'Copy the Application (client) ID and your Directory (tenant) ID into the issuer.', 'Under Certificates & secrets, create a client secret and paste its value here.'],
  },
  google: {
    label: 'Google Workspace', issuer: 'https://accounts.google.com',
    steps: ['In Google Cloud console, open APIs & Services, then Credentials.', 'Create an OAuth client ID of type Web application.', 'Add the redirect URI below as an authorised redirect URI.', 'Paste the client ID and client secret here. Only accounts on your verified domains can sign in.'],
  },
  okta: {
    label: 'Okta', issuer: 'https://<your-org>.okta.com',
    steps: ['In Okta, create an OIDC Web Application app integration.', 'Add the redirect URI below as a sign-in redirect URI.', 'Assign the app to your staff and student groups.', 'Paste the client ID and client secret here.'],
  },
  oidc: {
    label: 'Other OpenID Connect provider', issuer: 'https://login.yourschool.edu',
    steps: ['Register Cerbyl as a confidential web client with the authorization-code flow.', 'Add the redirect URI below.', 'Allow the openid, email and profile scopes.', 'Paste the issuer, client ID and client secret here.'],
  },
};

const blankForm = { provider: 'microsoft', issuer: '', client_id: '', client_secret: '', default_role: 'student', auto_provision: false, enforced: false };
const formatDate = value => value ? new Date(`${value}Z`).toLocaleString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : 'Never';

function CopyField({ label, value, onCopied }) {
  return <div className="b2b-copy-field">
    <span className="b2b-copy-label">{label}</span>
    <code>{value}</code>
    <button type="button" className="ci-action" aria-label={`Copy ${label}`} onClick={async () => {
      try { await navigator.clipboard.writeText(value); onCopied(`${label} copied.`); } catch { onCopied('Select the value and copy it manually.'); }
    }}><Copy size={13} aria-hidden="true" /> Copy</button>
  </div>;
}

export default function SchoolSignInSettings({ org, onNotice, onError }) {
  const [data, setData] = useState(null), [busy, setBusy] = useState(false), [confirming, setConfirming] = useState('');
  const [domain, setDomain] = useState(''), [form, setForm] = useState(blankForm), [tokenLabel, setTokenLabel] = useState(''), [newToken, setNewToken] = useState('');

  const apply = useCallback(result => {
    setData(result);
    if (result.sso) {
      const { provider, issuer, client_id, default_role, auto_provision, enforced } = result.sso;
      setForm({ provider, issuer, client_id, default_role, auto_provision, enforced, client_secret: '' });
    }
  }, []);

  useEffect(() => {
    let active = true;
    institution(`/companies/${org}/identity`).then(r => active && apply(r)).catch(e => active && onError(e.message));
    return () => { active = false; };
  }, [org, apply, onError]);

  async function run(work, message) {
    if (busy) return;
    setBusy(true); setConfirming(''); onError(''); onNotice('');
    try { const result = await work(); apply(result); if (message) onNotice(message); return result; }
    catch (e) { onError(e.message); return null; }
    finally { setBusy(false); }
  }
  const confirmable = (key, label, confirmLabel, work, message) => confirming === key
    ? <span className="b2b-confirm"><button type="button" disabled={busy} className="ci-action ci-action--danger" onClick={() => run(work, message)}>{confirmLabel}</button><button type="button" className="ci-action" onClick={() => setConfirming('')}>Cancel</button></span>
    : <button type="button" disabled={busy} className="ci-action" onClick={() => setConfirming(key)}>{label}</button>;

  if (!data) return <section className="b2b-panel"><p role="status">Loading sign-in settings…</p></section>;
  const verified = data.domains.filter(d => d.verified);
  const sso = data.sso;
  const provider = PROVIDERS[form.provider] || PROVIDERS.oidc;
  const status = !sso ? 'Not set up' : sso.status === 'active' ? 'On' : sso.status === 'draft' ? 'Saved, not on yet' : 'Off';

  return <>
    <section className="b2b-panel"><div className="ci-tile-texture" aria-hidden="true" />
      <div className="b2b-panel-head"><h2>School email domains</h2><span className="b2b-badge">{verified.length} verified</span></div>
      <p>Prove that your school owns its email domain before people can use school sign-in or directory sync. Add a DNS TXT record, then check it here.</p>
      <form className="b2b-form b2b-form--row" onSubmit={e => { e.preventDefault(); run(() => institution(`/companies/${org}/domains`, { domain }), 'Domain added. Add the TXT record below, then choose Check DNS.').then(r => r && setDomain('')); }}>
        <label>Domain<input required value={domain} onChange={e => setDomain(e.target.value)} placeholder="yourschool.edu" autoCapitalize="none" spellCheck="false" /></label>
        <button disabled={busy} className="ci-action ci-action--primary">Add domain</button>
      </form>
      <div className="b2b-list">{data.domains.map(d => <article className="b2b-row" key={d.id}>
        <div className="b2b-row-header"><div><h3 className="b2b-domain">{d.domain}</h3><small>{d.verified ? `Verified ${formatDate(d.verified_at)}` : 'Waiting for DNS verification'}</small></div>
          <div className="b2b-actions-inline"><span className={`b2b-pill ${d.verified ? 'is-on' : ''}`}>{d.verified ? 'Verified' : 'Pending'}</span>
            {!d.verified && <button type="button" disabled={busy} className="ci-action ci-action--primary" onClick={() => run(() => institution(`/companies/${org}/domains/${d.id}/verify`, {}), `${d.domain} is verified.`)}>Check DNS</button>}
            {confirmable(`domain:${d.id}`, 'Remove', `Remove ${d.domain}`, () => institution(`/companies/${org}/domains/${d.id}`, {}, 'DELETE'), `${d.domain} was removed.`)}</div></div>
        {!d.verified && <div className="b2b-dns">
          <CopyField label="Record type" value="TXT" onCopied={onNotice} />
          <CopyField label="Name (host)" value={d.txt_name} onCopied={onNotice} />
          <CopyField label="Value" value={d.txt_value} onCopied={onNotice} />
          <CopyField label="Request for school IT" onCopied={onNotice}
            value={`Please add a TXT record for Cerbyl sign-in at ${d.txt_name} with value ${d.txt_value}. If the DNS host adds ${d.domain} automatically, enter only ${d.txt_name.split('.')[0]} as the name. Keep existing TXT records and let me know when it is published.`} />
          <small>You can leave this page while IT adds the record. Return here and select Check DNS after the change has propagated.</small>
        </div>}
      </article>)}</div>
      {!data.domains.length && <p className="b2b-empty">No domains yet.</p>}
    </section>

    <section className="b2b-panel"><div className="ci-tile-texture" aria-hidden="true" />
      <div className="b2b-panel-head"><h2>Single sign-on</h2><span className={`b2b-pill ${sso?.status === 'active' ? 'is-on' : ''}`}>{status}</span></div>
      <p>Let teachers and students sign in with their school account through Microsoft, Google Workspace, Okta or any OpenID Connect provider.</p>
      {sso && <dl className="b2b-stats b2b-stats--3">
        <div><dt>Linked accounts</dt><dd>{sso.linked_accounts}</dd></div>
        <div><dt>Last school sign-in</dt><dd className="b2b-stat-text">{formatDate(sso.last_login_at)}</dd></div>
        <div><dt>Password sign-in</dt><dd className="b2b-stat-text">{sso.enforced && sso.status === 'active' ? 'Blocked for members' : 'Allowed'}</dd></div>
      </dl>}
      <form className="b2b-form" onSubmit={e => { e.preventDefault(); run(() => institution(`/companies/${org}/sso`, { ...form, client_secret: form.client_secret || null }, 'PUT'), sso ? 'Sign-in settings saved.' : 'Settings saved. Turn on single sign-on when you are ready.'); }}>
        <div className="b2b-inline-fields">
          <label>Identity provider<select value={form.provider} onChange={e => setForm({ ...form, provider: e.target.value })}>{Object.entries(PROVIDERS).map(([k, p]) => <option key={k} value={k}>{p.label}</option>)}</select></label>
          <label>Issuer URL<input required type="url" value={form.issuer} onChange={e => setForm({ ...form, issuer: e.target.value })} placeholder={provider.issuer} spellCheck="false" /></label>
        </div>
        <details className="b2b-detail b2b-setup"><summary>How to set up {provider.label}</summary><ol>{provider.steps.map(s => <li key={s}>{s}</li>)}</ol></details>
        <CopyField label="Redirect URI" value={data.redirect_uri} onCopied={onNotice} />
        <div className="b2b-inline-fields">
          <label>Client ID<input required value={form.client_id} onChange={e => setForm({ ...form, client_id: e.target.value })} spellCheck="false" autoComplete="off" /></label>
          <label>Client secret<input type="password" required={!sso?.has_secret} value={form.client_secret} onChange={e => setForm({ ...form, client_secret: e.target.value })} placeholder={sso?.has_secret ? 'Saved. Leave blank to keep it.' : ''} autoComplete="new-password" /><span>Stored encrypted. Never shown again.</span></label>
        </div>
        <label>Role for people who join through school sign-in<select value={form.default_role} onChange={e => setForm({ ...form, default_role: e.target.value })}><option value="student">Student</option><option value="educator">Teacher</option></select><span>Invited people keep the role on their invitation.</span></label>
        <label className="b2b-check"><input type="checkbox" checked={form.auto_provision} onChange={e => setForm({ ...form, auto_provision: e.target.checked })} />Let anyone with a verified school email join without an invitation (uses a seat)</label>
        <label className="b2b-check"><input type="checkbox" checked={form.enforced} onChange={e => setForm({ ...form, enforced: e.target.checked })} />Require school sign-in: block password and Google sign-in for school email addresses</label>
        {form.enforced && <small className="b2b-warning"><ShieldCheck size={13} aria-hidden="true" /> As the owner you keep password sign-in, so you can fix settings if your provider has an outage.</small>}
        <div className="b2b-actions-inline">
          <button disabled={busy} className="ci-action ci-action--primary">{busy ? 'Checking provider…' : 'Save settings'}</button>
          {sso && sso.status !== 'active' && <button type="button" disabled={busy || !verified.length} className="ci-action" onClick={() => run(() => institution(`/companies/${org}/sso/status`, { status: 'active' }), 'Single sign-on is on. People can choose “Sign in with your school” on the login page.')}>Turn on single sign-on</button>}
          {sso?.status === 'active' && confirmable('sso-off', 'Turn off', 'Turn off single sign-on', () => institution(`/companies/${org}/sso/status`, { status: 'disabled' }), 'Single sign-on is off. Members can sign in with their password again.')}
          {sso && confirmable('sso-remove', 'Remove connection', 'Remove the connection', () => institution(`/companies/${org}/sso`, {}, 'DELETE'), 'The identity provider connection was removed.')}
        </div>
        {sso && sso.status !== 'active' && !verified.length && <small>Verify a domain above before turning on single sign-on.</small>}
      </form>
    </section>

    <section className="b2b-panel"><div className="ci-tile-texture" aria-hidden="true" />
      <div className="b2b-panel-head"><h2>Directory sync (SCIM)</h2><span className="b2b-badge">{data.scim.tokens.length} active {data.scim.tokens.length === 1 ? 'token' : 'tokens'}</span></div>
      <p>Connect Microsoft Entra ID, Okta or Google to add, update and remove people automatically. Only addresses on your verified domains are accepted, and removals turn access off without deleting anyone&rsquo;s work. Set a person&rsquo;s user type to Teacher to give them teacher access.</p>
      <CopyField label="SCIM base URL" value={data.scim.base_url} onCopied={onNotice} />
      {newToken && <div className="b2b-secret" role="status"><strong>Copy this token now. You won&rsquo;t see it again.</strong><CopyField label="Secret token" value={newToken} onCopied={onNotice} /><button type="button" className="ci-action" onClick={() => setNewToken('')}>I&rsquo;ve saved it</button></div>}
      <form className="b2b-form b2b-form--row" onSubmit={e => { e.preventDefault(); run(() => institution(`/companies/${org}/scim-tokens`, { label: tokenLabel || 'Directory sync' }), 'Token created. Paste it into your identity provider.').then(r => { if (r?.token) { setNewToken(r.token); setTokenLabel(''); } }); }}>
        <label>Token name<input maxLength={80} value={tokenLabel} onChange={e => setTokenLabel(e.target.value)} placeholder="Entra ID provisioning" /></label>
        <button disabled={busy || !verified.length} className="ci-action ci-action--primary">Create token</button>
      </form>
      {!verified.length && <small>Verify a domain above before creating a directory token.</small>}
      <div className="b2b-list">{data.scim.tokens.map(t => <article className="b2b-row b2b-row-header" key={t.id}>
        <div><h3>{t.label}</h3><small>{t.prefix}… · Created {formatDate(t.created_at)} · Last used {formatDate(t.last_used_at)}</small></div>
        {confirmable(`token:${t.id}`, 'Revoke', 'Revoke token', () => institution(`/companies/${org}/scim-tokens/${t.id}`, {}, 'DELETE'), `${t.label} was revoked. Sync using it stops immediately.`)}
      </article>)}</div>
    </section>
  </>;
}
