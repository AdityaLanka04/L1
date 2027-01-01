# Upcoming steps

What's left before the school features go live or are shown in a business meeting or pitch.
Updated 1 Jan 2027. Details for each step are in `B2B-LAUNCH-CHECKLIST.md`.

---

## Where things stand

| Check | Result |
|---|---|
| Frontend production build (`CI=true npm run build`) | ✅ Passes, no lint warnings |
| Frontend tests | ✅ 491/491 |
| Mobile typecheck (`tsc --noEmit`) | ✅ No errors |
| Backend tests (full suite, one run) | ✅ 886 passed, 7 skipped |
| Migrations | A fresh SQLite database reached the single head `j2p20261229`. `alembic check` still reports table, index and foreign key differences outside `chat_papers`. |
| Security lint (bandit) on new backend code | ✅ No real issues |

All three Redis queue tests passed. The seven remaining skips require separate opt-ins for one PostgreSQL learning path test and six live TypeSafe checks.

The pre-launch review (`3f8d10cc`) and follow-up tests cover three fixes.
- The 50-photo paper review test checks that `backend/worker.py` closes every download before removing the temporary folder, as Windows requires.
- `B2B-LAUNCH-CHECKLIST.md` lists `j2p20261229` as the migration head.
- `StudentLearningNavigation.test.js` checks the student's local date for a UTC deadline, including when it falls on the next calendar day.

---

## 1. Before going live (must do)

- [ ] **Set `SSO_ENCRYPTION_KEY` in production**, using the same stable Fernet key on every instance. Without it, saving school sign-in or Canvas settings fails with an error.
  Generate: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
- [ ] Set the other production environment variables listed in checklist §1.2: `ADMIN_EMAILS`, `SSO_REDIRECT_BASE_URL`, `PUBLIC_API_URL`, `CANVAS_ALLOWED_HOSTS` (only for Canvas sites outside instructure.com), SMTP, school billing and OCR.
- [ ] Add these Stripe webhook events to `https://api.cerbyl.com/api/subscription/webhook`:
  - [ ] `checkout.session.completed`
  - [ ] `checkout.session.async_payment_succeeded`
  - [ ] `checkout.session.async_payment_failed`
  - [ ] `checkout.session.expired`
- [ ] Ship a new mobile (EAS) build so phones get the native **School** screen (see `mobile/RELEASING.md`).
- [ ] After deploying, confirm the backend started at migration `j2p20261229`. The backend upgrades the database on startup.
- [ ] Back up the database, then run the one-off scripts from `backend/`, first as a dry run and then with `--apply`:
  - [ ] `python scripts/rotate_school_secrets.py`
  - [ ] `python scripts/reconcile_class_copies.py`

## 2. Test with real accounts on staging

So far these features have only been tested against stand-ins in the automated tests.

- [ ] **School sign-in:** an Entra, Google or Okta app with redirect URI `https://cerbyl.com/sso/callback`. Verify the domain through DNS, turn on SSO, then turn on "Require school sign-in". Students must not be able to sign in with a password, and the owner still must.
- [ ] **Directory sync (SCIM):** add a test user, then disable them, and check they appear and are deactivated in People.
- [ ] **Payments:** in Stripe test mode, buy 30 seats for 12 months with card `4242 4242 4242 4242`. Check the licence, the end date and the Activity log. Cancel a checkout and check that nothing changed.
- [ ] **Invitation emails:** send one and click its link. Then use Resend and check that the old link stops working.
- [ ] **Canvas:** set up the developer key, then have two teachers sign in separately and check each can only use their own access. Review student matches, send grades, send again and check nothing is duplicated, then disconnect.
- [ ] **AI features:** check that a scanned PDF and a phone photo become searchable. Generate a class quiz and check every answer key. Check that Restricted and Guided AI policies work in AI Chat. Check that Course Tutor attaches the class sources.
- [ ] **Operator console:** at `/admin/schools`, edit a licence, appoint an owner, then suspend and restore a test school.
- [ ] **Mobile:** check the School tile as a student, a teacher and an owner.

## 3. Decisions needed

- [ ] **Row 88 ("Turn a saved Study paper into a class quiz"):** drop the row, or define what a Study paper is. Generated Question Bank papers already import as a checkpoint.

## 4. Say this plainly in pitches and business meetings

- Only **Canvas** grade sync exists. Moodle, Google Classroom and LTI 1.3 are not built.
- School sign-in supports **OpenID Connect only** (Entra, Google, Okta). Some older university systems need SAML, which isn't supported.
- The AI policy check catches pasted and reordered assignment text, but **rewording can get around it**, and it doesn't cover other AI tools.
- On mobile, the School screen covers daily use. Submitting work, grading and editing still open the web pages.
- Invitation emails for 3 or more people are queued. If delivery hasn't been confirmed after 15 minutes, check with the recipient before resending, because resending makes the old link stop working.

## 5. Completed test improvements

- [x] Combine the two Analytics loading tests into one that checks the initial loading message and the loaded page without a 100 ms deadline.
- [x] Run the Redis queue tests on Ubuntu in the [Product trust regressions workflow](.github/workflows/test-product-trust.yml).
