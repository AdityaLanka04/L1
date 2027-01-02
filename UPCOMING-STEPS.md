# Upcoming steps

What's left before the school features go live or are shown in a business meeting or pitch.
Updated 2 Jan 2027. Details for each step are in `B2B-LAUNCH-CHECKLIST.md`.

---

## Where things stand

| Check | Result |
|---|---|
| Frontend production build (`CI=true npm run build`) | ✅ Passes, no lint warnings |
| Frontend tests | ✅ 497/497, plus the deadline test in UTC+14 |
| Mobile typecheck (`tsc --noEmit`) | ✅ No errors. Runs on every mobile pull request |
| Backend: fast CI checks (`test-product-trust.yml`) | ✅ All pass on Ubuntu: trust, B2B, migrations, paper reviews, battles, websocket relay (also against real Redis), conversions, PDF export |
| Backend: full suite (`test-backend-full.yml`) | ✅ 925 passed, 7 skipped on Ubuntu with real dependencies and Redis (2 Jan 2027, commit `aa2aec82`). Runs on every backend change |
| Migrations | ✅ Single head `k1b20270101`. `alembic check` passes on a fresh database in CI |
| Security lint (bandit, medium and high) on backend code changed 1–2 Jan | ✅ No issues |

The seven skipped backend tests are opt-in: one PostgreSQL learning path test (`LEARNING_PATH_DATABASE_TEST=1`) and six live TypeSafe checks (`TYPESAFE_RUN_LIVE_TESTS=1` plus `TYPESAFE_API_KEY`).

### Fixed since the pre-launch review

- **Quiz battles** no longer send the answer key to players mid-game. The server checks each answer, locks it, and then reveals that question's key. Timing for speed-mode ties, time limits, Sudden Death and Blitz are all enforced on the server. A reload resumes where the player left off (`PROJECT_REVIEW.md` #8).
- **Notifications** reach users on any of the 4 backend workers through Redis, and each user can have several tabs or devices connected (`PROJECT_REVIEW.md` #7).
- **Conversions**:
  - Long sources are sampled fairly instead of being cut at 4,000 characters, and the dialog warns when text was sampled.
  - Every setting the dialog shows now reaches the AI: count, difficulty, depth and note format.
  - Flashcards → questions uses every card, not just the first 20.
  - Questions → flashcards no longer copies questions from sets the user doesn't own.
  - Text from the user's cards and questions is escaped in the generated notes.
  - Question "PDF" export returns a real PDF.
- **Tests and tooling:**
  - Timing-based test failures are removed.
  - The deadline test now proves the next-day case.
  - `alembic check` and the mobile typecheck run in CI.
  - The full backend suite runs in CI. Its first run caught a real bug: the import/export service crashed at import when `GROQ_API_KEY` was missing. It now loads, and AI conversions report a clear error instead.

---

## 1. Before going live (must do)

- [ ] **Urgent: deploy the backend now.** The mobile over-the-air update with the new battle screen went out on 2 Jan 2027 (`mobile-release.yml` ships every push to `main` that touches `mobile/`). Until the backend runs `k1b20270101`, answering a battle question on a phone shows an error. Older app builds keep working against the new backend. Their in-game highlight just can't show the right answer.
- [ ] **Set `SSO_ENCRYPTION_KEY` in production**, using the same stable Fernet key on every instance. Without it, saving school sign-in or Canvas settings fails with an error.
  Generate: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
- [ ] **Confirm `ENVIRONMENT=production` on every backend instance.** `backend/services/school_sso.py` enforces the key above only in production. If `ENVIRONMENT` is missing, it quietly encrypts with a key derived from `SECRET_KEY`. Production mode also rejects SQLite and enables the production security settings.
- [ ] Set the other production environment variables listed in checklist §1.2: `ADMIN_EMAILS`, `SSO_REDIRECT_BASE_URL`, `PUBLIC_API_URL`, `CANVAS_ALLOWED_HOSTS` (only for Canvas sites outside instructure.com), SMTP, school billing and OCR.
- [ ] Add these Stripe webhook events to `https://api.cerbyl.com/api/subscription/webhook`:
  - [ ] `checkout.session.completed`
  - [ ] `checkout.session.async_payment_succeeded`
  - [ ] `checkout.session.async_payment_failed`
  - [ ] `checkout.session.expired`
- [ ] Ship a new mobile (EAS) build so phones get the native **School** screen (see `mobile/RELEASING.md`).
- [ ] After deploying, confirm the backend started at migration `k1b20270101`. The backend upgrades the database on startup.
- [ ] Confirm `REDIS_URL` (or `REDIS_HOST`) is set on every backend instance. The AI queue and cross-worker notifications need it. Admins can check `/api/debug/websocket-connections` on each worker.
- [ ] Back up the database, then run the one-off scripts from `backend/`, first as a dry run and then with `--apply`:
  - [ ] `python scripts/rotate_school_secrets.py`. Follow checklist §1.5 exactly: swap the keys, pause credential writes, then dry run, `--apply`, and a dry run that reports zero. Retire the old key only after that.
  - [ ] `python scripts/reconcile_class_copies.py`. Ambiguous documents are left for manual review (checklist §1.6).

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
- [ ] **Conversions:** convert a long note (over 40,000 characters) to flashcards and check the sampling warning appears. Try each note format (Structured, Q&A, Summary) from a question set and a playlist. Export a question set as PDF and open it.
- [ ] **Quiz battles:** play one battle on web and one on phone. During play, check the browser network tab: no question should include `correct_answer`. Reload mid-battle and check it resumes at the next question with the same clock. Send a challenge and check the invite appears for an opponent connected to another worker.

## 3. Decisions needed

- [ ] **Row 88 ("Turn a saved Study paper into a class quiz"):** drop the row, or define what a Study paper is. Generated Question Bank papers already import as a checkpoint.

## 4. Say this plainly in pitches and business meetings

- Only **Canvas** grade sync exists. Moodle, Google Classroom and LTI 1.3 are not built.
- School sign-in supports **OpenID Connect only** (Entra, Google, Okta). Some older university systems need SAML, which isn't supported.
- The AI policy check catches pasted and reordered assignment text, but **rewording can get around it**, and it doesn't cover other AI tools.
- On mobile, the School screen covers daily use. Submitting work, grading and editing still open the web pages.
- Invitation emails for 3 or more people are queued. If delivery hasn't been confirmed after 15 minutes, check with the recipient before resending, because resending makes the old link stop working.

## 5. Still open

- [ ] **Old weakness records.** Records from before the live weakness model can't be traced back to the feature that created them, and this was left as-is on purpose. All current writers of `UserWeakArea` are quiz paths (question bank, question submission, adaptive quiz), so the stored "quiz" label is accurate. The live model reports the real source for each topic.
- [ ] **Repository size.** `cerbyl_hs_mode_session.md` (11.9 MB sample coding session, "intentionally large for upload requirements") is tracked at the repo root and makes every clone bigger. Move it out of the repo once whatever needed it is done.
- [ ] **Mobile depth.** Submitting work, grading and editing still open the web pages (`PROJECT_REVIEW.md` #15).
