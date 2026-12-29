import { useEffect, useRef, useState } from 'react';
import { CreditCard } from 'lucide-react';
import { institution } from '../services/institutionService';

const money = (minor, currency) => {
  try { return new Intl.NumberFormat(undefined, { style: 'currency', currency: currency.toUpperCase() }).format(minor / 100); }
  catch { return `${(minor / 100).toFixed(2)} ${currency.toUpperCase()}`; }
};
const day = value => value ? new Date(value + (String(value).endsWith('Z') ? '' : 'Z')).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : '';
const STATUS = { paid: 'Paid', pending: 'Waiting for payment', expired: 'Checkout expired', failed: 'Payment failed' };

/* Owners buy seats and renew the licence online. The licence only changes once Stripe confirms payment. */
export default function SchoolBilling({ org, license, onNotice, onError, onPaid }) {
  const [info, setInfo] = useState(null), [busy, setBusy] = useState(false);
  const inUse = license.active + license.reserved;
  const [seats, setSeats] = useState(''), [months, setMonths] = useState(12);
  const synced = useRef(false);

  async function load() { const data = await institution(`/companies/${org}/billing`); setInfo(data); return data; }
  useEffect(() => {
    let live = true;
    load().then(data => { if (live) setSeats(String(Math.max(data.min_seats, inUse, license.seat_limit || 0))); }).catch(e => live && onError(e.message));
    // Returning from Stripe Checkout: confirm the payment straight away rather than waiting for the webhook.
    const params = new URLSearchParams(window.location.search);
    const session = params.get('session_id');
    if (!synced.current && params.get('billing')) {
      synced.current = true;
      window.history.replaceState(null, '', window.location.pathname);
      if (params.get('billing') === 'cancelled') onNotice('Checkout was cancelled. Nothing was charged.');
      else if (session) institution(`/companies/${org}/billing/sync`, { session_id: session })
        .then(p => { if (!live) return; onNotice(p.status === 'paid' ? `Payment received. Your licence now has ${p.seats} seats until ${day(p.license_expires_at)}.` : 'Payment is processing. Your licence updates as soon as it clears.'); onPaid?.(); load(); })
        .catch(e => live && onError(e.message));
    }
    return () => { live = false; };
  }, [org]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!info) return <section className="b2b-panel"><div className="ci-tile-texture" aria-hidden="true"/><p role="status">Loading billing…</p></section>;
  const minSeats = Math.max(info.min_seats, inUse);
  const count = Number(seats) || 0;
  const unit = Math.round(info.seat_price_minor * months / 12);
  const valid = count >= minSeats && count <= 100000;
  async function pay(e) {
    e.preventDefault(); if (busy || !valid) return;
    setBusy(true); onError('');
    try { const r = await institution(`/companies/${org}/billing/checkout`, { seats: count, months }); window.location.assign(r.checkout_url); }
    catch (err) { onError(err.message); setBusy(false); }
  }
  return <>
    <section className="b2b-panel"><div className="ci-tile-texture" aria-hidden="true"/>
      <div className="b2b-panel-head"><h2>Buy seats or renew</h2>{license.expires_at && <span className="b2b-badge">Current licence ends {day(license.expires_at)}</span>}</div>
      {!info.enabled ? <p>Online payment is not available for this school yet. Contact your Cerbyl operator for an invoice; they can update your seats and renewal date directly.</p> : <>
        <p>Every active student, teacher and owner uses one seat, and pending invitations hold one too. A renewal starts when your current licence ends, so you never lose days.</p>
        <form className="b2b-form" onSubmit={pay}>
          <div className="b2b-inline-fields">
            <label>Seats<input type="number" required min={minSeats} max={100000} value={seats} onChange={e => setSeats(e.target.value)}/><small>At least {minSeats}. Your school uses {inUse} today.</small></label>
            <fieldset className="b2b-term"><legend>Licence length</legend>{info.terms.map(t => <label key={t} className="b2b-check"><input type="radio" name="term" checked={months === t} onChange={() => setMonths(t)}/>{t} months · {money(Math.round(info.seat_price_minor * t / 12), info.currency)} per seat</label>)}</fieldset>
          </div>
          <dl className="b2b-quote" aria-live="polite"><div><dt>{valid ? `${count} seats × ${money(unit, info.currency)}` : 'Total'}</dt><dd>{valid ? money(unit * count, info.currency) : '—'}</dd></div></dl>
          <button disabled={busy || !valid} className="ci-action ci-action--primary b2b-pay"><CreditCard size={15} aria-hidden="true"/>{busy ? 'Opening secure checkout…' : 'Pay securely with Stripe'}</button>
          <small className="b2b-note">You'll pay on Stripe's secure page and get an emailed receipt. Cerbyl never sees your card details.</small>
        </form>
      </>}
    </section>
    {info.payments.length > 0 && <section className="b2b-panel"><div className="ci-tile-texture" aria-hidden="true"/><h2>Payment history</h2>
      <ul className="b2b-people">{info.payments.map(p => <li key={p.id}><span className="b2b-person"><strong>{money(p.amount_minor, p.currency)} · {p.seats} seats, {p.months} months</strong><small>{STATUS[p.status] || p.status} · {day(p.paid_at || p.created_at)}{p.license_expires_at ? ` · licence to ${day(p.license_expires_at)}` : ''}</small></span><span className={`b2b-pill${p.status === 'paid' ? ' is-on' : p.status === 'failed' ? ' is-warn' : ''}`}>{STATUS[p.status] || p.status}</span></li>)}</ul>
    </section>}
  </>;
}
