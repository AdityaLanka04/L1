"""Online school licence payments: server-priced Stripe Checkout, verified before the licence changes."""
import hashlib
import hmac
import importlib.util
import json
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect

from test_b2b_journey import world  # noqa: F401  (pytest fixture; also sets test env)
import models
from routes import subscription
from services import school_billing


class Resp:
    def __init__(self, data, ok=True): self._data, self.ok, self.text = data, ok, json.dumps(data)
    def json(self): return self._data


class FakeStripe:
    def __init__(self): self.sessions, self.created = {}, []

    def post(self, url, data=None, headers=None, timeout=None):
        assert url.endswith('/checkout/sessions') and headers['Authorization'] == 'Bearer sk_test_school'
        self.created.append(data)
        sid = f'cs_test_{len(self.sessions) + 1}'
        amount = int(data['line_items[0][price_data][unit_amount]']) * int(data['line_items[0][quantity]'])
        meta = {k[9:-1]: v for k, v in data.items() if k.startswith('metadata[')}
        self.sessions[sid] = {'id': sid, 'status': 'open', 'payment_status': 'unpaid', 'amount_total': amount,
                              'currency': data['line_items[0][price_data][currency]'], 'metadata': meta, 'payment_intent': None}
        return Resp({'id': sid, 'url': f'https://checkout.stripe.test/{sid}'})

    def get(self, url, headers=None, timeout=None):
        sid = url.rsplit('/', 1)[-1]
        return Resp(self.sessions[sid]) if sid in self.sessions else Resp({}, ok=False)

    def pay(self, sid, **over):
        self.sessions[sid].update({'status': 'complete', 'payment_status': 'paid', 'payment_intent': 'pi_123', **over})


@pytest.fixture
def stripe(world, monkeypatch):
    fake = FakeStripe()
    monkeypatch.setattr(school_billing.requests, 'post', fake.post)
    monkeypatch.setattr(school_billing.requests, 'get', fake.get)
    for k, v in {'STRIPE_SECRET_KEY': 'sk_test_school', 'STRIPE_WEBHOOK_SECRET': 'whsec_test', 'SCHOOL_SEAT_PRICE_MINOR': '120000',
                 'SCHOOL_BILLING_CURRENCY': 'INR', 'SCHOOL_MIN_SEATS': '10', 'APP_BASE_URL': 'https://app.cerbyl.test', 'ALLOWED_ORIGINS': 'https://app.cerbyl.test'}.items():
        monkeypatch.setenv(k, v)
    db, users, c, login, org, sid, token = world
    c.app.include_router(subscription.router)
    login(0)
    return fake


def checkout(c, org, seats=30, months=12):
    return c.post(f'/api/institution/companies/{org}/billing/checkout', json={'seats': seats, 'months': months})


def webhook(c, event):
    body = json.dumps(event)
    ts = int(time.time())
    sig = hmac.new(b'whsec_test', f'{ts}.{body}'.encode(), hashlib.sha256).hexdigest()
    return c.post('/api/subscription/webhook', content=body, headers={'Stripe-Signature': f't={ts},v1={sig}', 'Content-Type': 'application/json'})


def event(eid, kind, session):
    return {'id': eid, 'type': kind, 'created': int(time.time()), 'data': {'object': session}}


def test_owner_sees_prices_and_starts_a_server_priced_checkout(world, stripe):
    db, users, c, login, org, sid, token = world
    info = c.get(f'/api/institution/companies/{org}/billing').json()
    assert info['enabled'] is True and info['seat_price_minor'] == 120000 and info['currency'] == 'inr' and info['terms'] == [6, 12]
    r = checkout(c, org, 30, 6); assert r.status_code == 200, r.text
    assert r.json()['checkout_url'] == 'https://checkout.stripe.test/cs_test_1'
    form = stripe.created[0]
    assert form['mode'] == 'payment' and form['line_items[0][quantity]'] == '30'
    assert form['line_items[0][price_data][unit_amount]'] == '60000'  # half a year
    assert form['metadata[kind]'] == 'school_licence' and form['metadata[organization_id]'] == str(org)
    assert form['success_url'] == 'https://app.cerbyl.test/company?billing=success&session_id={CHECKOUT_SESSION_ID}'
    assert form['customer_email'] == users[0].email
    payment = db.query(models.OrganizationPayment).one()
    assert (payment.amount_minor, payment.currency, payment.status) == (1800000, 'inr', 'pending')
    # The licence does not change until payment is confirmed.
    assert db.get(models.OrganizationLicense, org).seat_limit == 25


def test_checkout_validation_and_permissions(world, stripe, monkeypatch):
    db, users, c, login, org, sid, token = world
    assert checkout(c, org, 5).status_code == 422  # below the minimum
    assert checkout(c, org, 30, 3).status_code == 422  # unsupported term
    login(1)
    assert checkout(c, org).status_code == 404  # teachers cannot buy
    assert c.get(f'/api/institution/companies/{org}/billing').status_code == 404
    login(0)
    monkeypatch.setenv('SCHOOL_SEAT_PRICE_MINOR', '0')
    assert c.get(f'/api/institution/companies/{org}/billing').json()['enabled'] is False
    assert checkout(c, org).status_code == 503
    assert not stripe.created and not db.query(models.OrganizationPayment).count()


def test_webhook_extends_the_licence_once_after_payment(world, stripe):
    db, users, c, login, org, sid, token = world
    before = db.get(models.OrganizationLicense, org).expires_at
    checkout(c, org, 40, 12)
    session = stripe.sessions['cs_test_1']
    # A completed-but-unpaid session (e.g. bank transfer pending) changes nothing.
    assert webhook(c, event('evt_1', 'checkout.session.completed', session)).json() == {'received': True, 'handled': False}
    assert db.get(models.OrganizationLicense, org).seat_limit == 25
    stripe.pay('cs_test_1')
    r = webhook(c, event('evt_2', 'checkout.session.async_payment_succeeded', stripe.sessions['cs_test_1']))
    assert r.json() == {'received': True, 'handled': True}, r.text
    license = db.get(models.OrganizationLicense, org); db.refresh(license)
    assert license.seat_limit == 40 and license.plan == 'annual'
    assert license.expires_at.date() == school_billing.add_months(before, 12).date()  # added after the current end
    assert webhook(c, event('evt_2', 'checkout.session.async_payment_succeeded', stripe.sessions['cs_test_1'])).json()['duplicate'] is True
    webhook(c, event('evt_3', 'checkout.session.completed', stripe.sessions['cs_test_1']))
    db.refresh(license)
    assert license.expires_at.date() == school_billing.add_months(before, 12).date()  # not extended twice
    data = c.get(f'/api/institution/companies/{org}').json()
    assert data['audit'][0]['action'] == 'license_paid' and '48,000.00 INR' in data['audit'][0]['detail']
    payments = c.get(f'/api/institution/companies/{org}/billing').json()['payments']
    assert payments[0]['status'] == 'paid' and payments[0]['license_expires_at']
    assert db.get(models.BillingEvent, 'evt_2').amount_minor == 4800000


def test_forged_or_mismatched_payments_never_change_the_licence(world, stripe):
    db, users, c, login, org, sid, token = world
    checkout(c, org, 40, 12)
    # The webhook body claims payment, but Stripe itself says unpaid.
    forged = {**stripe.sessions['cs_test_1'], 'payment_status': 'paid'}
    assert webhook(c, event('evt_9', 'checkout.session.completed', forged)).json()['handled'] is False
    # Paid, but for less than the order.
    stripe.pay('cs_test_1', amount_total=100)
    assert webhook(c, event('evt_10', 'checkout.session.completed', stripe.sessions['cs_test_1'])).status_code == 400
    assert db.get(models.OrganizationLicense, org).seat_limit == 25
    # An unsigned webhook is rejected outright.
    assert c.post('/api/subscription/webhook', content=json.dumps(event('evt_11', 'checkout.session.completed', forged))).status_code == 400


def test_success_page_sync_and_expired_checkouts(world, stripe):
    db, users, c, login, org, sid, token = world
    checkout(c, org, 30, 12); checkout(c, org, 50, 12)
    stripe.pay('cs_test_2')
    r = c.post(f'/api/institution/companies/{org}/billing/sync', json={'session_id': 'cs_test_2'})
    assert r.status_code == 200 and r.json()['status'] == 'paid'
    assert db.get(models.OrganizationLicense, org).seat_limit == 50
    stripe.sessions['cs_test_1']['status'] = 'expired'
    webhook(c, event('evt_20', 'checkout.session.expired', stripe.sessions['cs_test_1']))
    assert db.query(models.OrganizationPayment).filter_by(stripe_session_id='cs_test_1').one().status == 'expired'
    # Another school's owner cannot sync this session.
    other = models.Organization(name='Other', slug='other-school'); db.add(other); db.flush()
    db.add(models.OrganizationMembership(organization_id=other.id, user_id=users[3].id, role='owner')); db.commit()
    login(3)
    assert c.post(f'/api/institution/companies/{other.id}/billing/sync', json={'session_id': 'cs_test_2'}).status_code == 404


def test_expired_licence_restarts_from_today(world, stripe):
    db, users, c, login, org, sid, token = world
    db.get(models.OrganizationLicense, org).expires_at = datetime.utcnow() - timedelta(days=40); db.commit()
    checkout(c, org, 25, 6); stripe.pay('cs_test_1')
    c.post(f'/api/institution/companies/{org}/billing/sync', json={'session_id': 'cs_test_1'})
    license = db.get(models.OrganizationLicense, org); db.refresh(license)
    assert license.plan == 'cohort' and (license.expires_at - datetime.utcnow()).days in range(180, 185)
    login(0)
    assert c.post(f'/api/institution/companies/{org}/invitations', json={'entries': [{'email': 'new@example.com', 'role': 'student'}], 'send_email': False}).status_code == 201


def test_payment_migration_round_trips():
    engine = create_engine('sqlite://')
    models.Base.metadata.create_all(engine, tables=[t for t in models.Base.metadata.sorted_tables if t.name != 'organization_payments'])
    file = Path(__file__).resolve().parents[1] / 'alembic/versions/h8p20261229_school_payments.py'
    spec = importlib.util.spec_from_file_location('revision', file); module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)): module.upgrade()
        assert {c['name'] for c in inspect(conn).get_columns('organization_payments')} == set(models.Base.metadata.tables['organization_payments'].columns.keys())
        with Operations.context(MigrationContext.configure(conn)): module.downgrade()
        assert 'organization_payments' not in inspect(conn).get_table_names()
