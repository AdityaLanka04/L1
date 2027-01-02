# B2B launch checklist

What to do before the school features go live, how to test them with real services, and what is still open.
Updated 1 Jan 2027. Feature status lives in `Cerbyl-B2B-Features.xlsx` (200 Yes, 1 No).

---

## 1. Deploy steps (do these in order)

### 1.1 Run the database migrations

School migrations join the class study branch at revision `j0m20261229`. Apply the subsequent Canvas, Course Tutor and paper review revisions before starting the updated app. Alembic applies any missing migrations from both branches.

| Revision | Adds |
|---|---|
| `d4g20261226` | Groups (Class 11, NEET…) and `class_sections.group_id` |
| `e5s20261228` | School SSO, verified domains, SCIM tokens |
| `f6i20261228` | Invitation email delivery status |
| `g7t20261229` | Co-teachers and group teachers |
| `h8p20261229` | Online licence payments |
| `i9l20261229` | Canvas connection and grade sync links |
| `j0m20261229` | Joins `i9l20261229` and `a7b20261225` without changing tables |
| `j1c20261229` | Teacher OAuth grants, student matches and class-bound dashboard tutor chats |
| `j2p20261229` | Private AI Chat paper reviews (`chat_papers`) |
| `k1b20270101` | Server-checked quiz battle answers: `quiz_battles.challenger_started_at` and `opponent_started_at`, plus a unique index on `battle_answers` |

```bash
cd backend
alembic upgrade head
alembic current
```

Verify that `alembic current` shows `k1b20270101 (head)`. The backend also runs `alembic upgrade head` on startup, so a deploy applies these automatically.

### 1.2 Set environment variables

Add these to the production backend environment. All of them are documented in `backend/.env.example`.

| Variable | Needed for | Example / notes |
|---|---|---|
| `ENVIRONMENT` | Production safeguards | `production`. Required: `SSO_ENCRYPTION_KEY` is only enforced in production mode. Without it, credentials are encrypted with a key derived from `SECRET_KEY` |
| `ADMIN_EMAILS` | `/admin/schools` operator console | Comma-separated Cerbyl staff emails |
| `SSO_REDIRECT_BASE_URL` | School SSO, links in emails | `https://cerbyl.com` |
| `PUBLIC_API_URL` | SCIM base URL shown to admins | `https://api.cerbyl.com` |
| `SSO_ENCRYPTION_KEY` | Encrypting SSO and Canvas credentials | Required to write credentials in production. Set a stable Fernet key in the secret manager for every instance. |
| `SSO_PREVIOUS_ENCRYPTION_KEY` | Reading an older dedicated key during rotation | Remove after all rows have migrated. |
| `CANVAS_ALLOWED_HOSTS` | Custom Canvas installations | Comma-separated hostnames approved by the platform operator. Canvas subdomains of instructure.com work by default. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL` | Invitation emails | Already used for sign-up codes. Without SMTP, owners copy links by hand |
| `SCHOOL_SEAT_PRICE_MINOR` | Online school payments | Per seat per year in the smallest unit, e.g. `120000` = ₹1,200. `0` turns online payment off |
| `SCHOOL_BILLING_CURRENCY` | Online school payments | `inr` |
| `SCHOOL_MIN_SEATS` | Online school payments | `10` |
| `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET` | Online school payments | Already set for personal plans |
| `AI_OCR_ENABLED`, `AI_OCR_MAX_PAGES` | Reading scans and photos | `true`, `40`. Caps AI cost per scanned document |
| `REDIS_URL` (or `REDIS_HOST`) | AI job queue, real-time notifications across workers | Already needed by the AI queue. Without it, invites and live battle updates only reach users whose socket is on the same worker. `WEBSOCKET_REDIS_ENABLED=false` turns the relay off |

### 1.3 Stripe dashboard

The existing webhook endpoint `https://api.cerbyl.com/api/subscription/webhook` now also handles school payments. Add these events to it:

- [ ] `checkout.session.completed` (probably already on)
- [ ] `checkout.session.async_payment_succeeded`
- [ ] `checkout.session.async_payment_failed`
- [ ] `checkout.session.expired`

### 1.4 Mobile app

- [ ] Ship a new EAS build so the native **School** screen reaches phones (see `mobile/RELEASING.md`).

### 1.5 School credential rotation (after the deploy)

Keep the existing `SECRET_KEY` while migrating legacy rows. Make a protected backup of the database and keys. For an existing dedicated key, move it to `SSO_PREVIOUS_ENCRYPTION_KEY` and set the new value in `SSO_ENCRYPTION_KEY` on all instances. The development-only `backend/.env.school.local` file is ignored by Git and Docker. It must stay on the developer machine.

From `backend/`, run `python scripts/rotate_school_secrets.py` to verify that every credential can be decrypted. Pause school credential writes for the migration. Run with `--apply`, then repeat the dry run and verify it reports zero. Only then retire the previous key or change the login signing secret. Missing decryption keys cause a rollback. If a key was already lost, restore it from backup or reconnect the affected service.

### 1.6 Class copy migration (after the deploy)

Run `python scripts/reconcile_class_copies.py` from `backend/` against a backup first. The dry run counts active, revoked and ambiguous copies. With `--apply`, the script tags uniquely identified active imports and removes confirmed former-class copies from ContextHub, including indexed passages and stored files. Check storage cleanup logs. Ambiguous documents are left for manual review. The script leaves personal uploads, submitted work, past answers and downloaded files alone.

---

## 2. Test with real services before telling schools

Live checks on 29 December used a synthetic scan and SMTP connectivity only. The vision service returned all four lines, including the fraction 3/10. SMTP accepted EHLO, certificate-verified STARTTLS and NOOP. No login or delivery was attempted. The student, educator and owner screens rendered on an isolated iOS simulator with synthetic data. Complete the remaining checks on staging with authorised test accounts.

### School sign-in (SSO) and directory sync
- [ ] Create an app in **Microsoft Entra ID** (or Google Workspace or Okta) with redirect URI `https://cerbyl.com/sso/callback`.
- [ ] Company workspace → **Sign-in** tab: add the school domain, add the DNS TXT record, click **Check DNS**.
- [ ] Save the provider settings, turn SSO on, and sign in with "Sign in with your school".
- [ ] Turn on "Require school sign-in". Check that password login is blocked for a student and still works for the owner.
- [ ] Create a SCIM token and connect Entra provisioning. Add, then disable, a test user and check that they appear and get deactivated in People.

### Payments
- [ ] Use Stripe **test mode** keys. Go to **Billing** tab → buy 30 seats for 12 months with card `4242 4242 4242 4242`.
- [ ] After returning, check that the licence shows 30 seats and the new end date, and that Activity shows "License paid".
- [ ] Cancel a checkout and check that nothing changed.

### Invitation emails
- [ ] Invite your own email. Check that the email arrives, the button works, and the invitation shows "Emailed".
- [ ] Click **Resend** and check that the old link stops working.

### Canvas grade sync
- [ ] In **LMS**, copy the redirect URI. Have the Canvas administrator enable an [API developer key](https://developerdocs.instructure.com/services/canvas/oauth2/file.developer_keys) for that exact URI. Limit access to the course, student roster, assignment creation and updates, and grade submission endpoints used by Cerbyl.
- [ ] Save the developer key ID and secret. Have two teachers separately choose **Sign in to Canvas** in their gradebooks. Verify each teacher can only use their own authorisation. Test expiry, refresh and disconnection using the [Canvas OAuth endpoints](https://developerdocs.instructure.com/services/canvas/oauth2/file.oauth_endpoints).
- [ ] Link a test course. Choose **Review student matches**, confirm a different-email student against the Canvas roster and save. Check that duplicate or missing identities are skipped. Choose **Send grades now**. Verify both students in Canvas.
- [ ] Existing shared-token connections still operate in legacy mode. After switching to teacher sign-in, revoke old shared tokens in Canvas. A school disconnect clears saved class links, student matches and local grants. Revoke any remaining grants in Canvas as well.
- [ ] In Canvas, check for an assignment named "… (Cerbyl)" with the scores. Send again and check that it updates and doesn't duplicate.

### AI features
- [ ] Upload a scanned (image-only) PDF and a phone photo of notes to ContextHub. Check that both become searchable.
- [ ] Teacher: Learning studio → **Import from my library or generate from class material** → generate a quiz. Check every answer key.
- [ ] Student: set an assignment to **Restricted**, paste its text into AI Chat, and check that it refuses. Set it to **Guided** and check that it gives hints only.
- [ ] Student: open **Course Tutor**. Check that AI Chat says the class sources are attached, and that a ContextHub folder "Class · CODE · section" exists.

### Operator console
- [ ] Sign in with an `ADMIN_EMAILS` account and open `/admin/schools`. Edit a licence, appoint an owner, then suspend and restore a test school.

### Mobile
- [ ] On a phone, check the **Explore → school** tile as a student, a teacher and an owner.

---

## 3. Regression checks and operating limits

- Run `python -m pytest backend/tests` as one batch after installing `backend/requirements-dev.txt`. Two groups need separate opt-ins. The PostgreSQL learning path test needs `LEARNING_PATH_DATABASE_TEST=1`. The six live TypeSafe support-classifier checks need `TYPESAFE_RUN_LIVE_TESTS=1` and `TYPESAFE_API_KEY`.
- `alembic check` passes on a fresh SQLite database and runs in the `trust` CI job. `backend/alembic/env.py` ignores:
  - SQLite foreign-key false positives, confirmed with `PRAGMA`;
  - the raw-SQL tables `embeddings`, `user_activity_log` and `api_key_pool_usage`;
  - indexes that migrations created but the models don't declare.

  A removed model index or a changed column is still reported.
- Quiz battles: `backend/tests/test_battle_server_answers.py` checks that the answer key stays hidden, that answers lock, and that the server controls timing. `test_websocket_relay.py` checks several sockets per user and delivery between workers. `test_websocket_relay_redis.py` repeats the relay check against a real Redis server in CI.
- Check both jobs in [Product trust regressions](.github/workflows/test-product-trust.yml). On Ubuntu, `redis-queue` installs `redis-server` and tests delivery and recovery over temporary Unix sockets. The `trust` job checks queued paper reviews with 10 documents and 50 photos.
- Run `CI=true npm test -- --watch=false --runInBand`, `npm run build` and `cd mobile && node_modules/.bin/tsc --noEmit`.
- Dashboard Course Tutor opens before importing up to 12 supported materials. Leave and reopen a chat to resume unfinished imports. Check a broken link alongside a working file. Remove a student and verify the class copy disappears while a personal upload with the same name remains.
- Cerbyl AI Chat checks text overlap against open assignments, including substantial reordering. Rewording can bypass this check. Other AI services are outside the policy. Explain this to schools before an assessment.
- Imports of three or more invitations queue email delivery after the request. Delivery uses an in-process background task. An interrupted worker can leave a queued invitation unconfirmed. After 15 minutes, check the recipient before using **Resend**. Resending invalidates the previous link.

---

## 4. Still open / ideas for next

- [ ] **Row 88: "Turn a saved Study paper into a class quiz".** There is no "Study paper" in the product. Either drop the row, or define what a Study paper is first. Generated papers in Question Bank already import as a checkpoint.
- [ ] **Other LMSs.** Only Canvas grade sync exists. Moodle, Google Classroom and LTI 1.3 grade passback are not built.
- [ ] **SAML SSO.** Only OpenID Connect is supported. Entra, Google and Okta all support it, but some older university systems only do SAML.
- [ ] **Mobile depth.** The School screen covers daily use; submitting work, grading and editing still open the web pages.

---

## 5. Where things live

| Area | Backend | Frontend |
|---|---|---|
| Operator console | `backend/routes/platform_admin.py` | `src/pages/AdminSchools.js` |
| SSO / SCIM | `backend/services/school_sso.py`, `routes/school_sso.py`, `routes/scim.py`, `routes/institution/identity.py` | `src/components/SchoolSignInSettings.js`, `src/pages/SsoCallback.js` |
| Invitations email | `backend/services/mailer.py`, `routes/institution/company.py` | `src/pages/CompanyWorkspace.js` (Invitations tab) |
| Co-teachers / groups | `routes/institution/company.py`, `helpers.py` (`_teaches_section`) | Cohorts and Groups tabs |
| Payments | `backend/services/school_billing.py` | `src/components/SchoolBilling.js` |
| Canvas | `backend/services/lms_sync.py`, `routes/institution/lms.py` | `src/components/SchoolLMSSettings.js` |
| Library import / generate | `backend/services/class_library_import.py`, `class_material_generation.py` | `src/components/ClassLibraryImport.js` |
| AI policy in chat | `backend/services/class_ai_policy.py`, `routes/chat.py` | `src/utils/aiPolicy.js` |
| ContextHub (PPTX, web, scans) | `backend/services/document_processor.py`, `routes/context.py`, `routes/institution/materials.py` | `src/pages/InstitutionClassroomPage.js` (Study Library) |
| Mobile | — | `mobile/src/screens/SchoolScreen.tsx` |
