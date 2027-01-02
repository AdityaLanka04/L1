# Upcoming steps

What's left before the school features go live or are shown in a business meeting or pitch.
Updated 1 Jan 2027. Details for each step are in `B2B-LAUNCH-CHECKLIST.md`.

---

## Where things stand

| Check | Result |
|---|---|
| Frontend production build (`CI=true npm run build`) | ✅ Passes, no lint warnings |
| Frontend tests | ✅ 493/493 |
| Mobile typecheck (`tsc --noEmit`) | ✅ No errors |
| Backend tests (full suite, one run) | ✅ 886 passed, 7 skipped |
| Migrations | ✅ A fresh SQLite database reaches the single head `k1b20270101`, and `alembic check` passes. Both run in CI. |
| Security lint (bandit) on new backend code | ✅ No real issues |

All three Redis queue tests passed. The seven remaining skips require separate opt-ins for one PostgreSQL learning path test and six live TypeSafe checks.

**Re-checked on 1 Jan 2027, after the battle and websocket fixes:** frontend 493/493 and the production build pass. Mobile typecheck passes. All CI backend tests pass in a fresh environment built only from `backend/requirements-product-tests.txt` (85 passed). The real-Redis websocket test skipped locally because there is no `redis-server` on Windows, and it runs in CI. The full backend suite was not re-run. It needs the complete `backend/requirements.txt`, including `torch`.

**`alembic check`** used to fail on a fresh database. `backend/alembic/env.py` now ignores exactly these known differences:
- SQLite foreign-key false positives. The filter compares with `PRAGMA foreign_key_list`, which shows `ON DELETE SET NULL` is in place.
- The tables `embeddings`, `user_activity_log` and `api_key_pool_usage`, which are created with raw SQL.
- Indexes that migrations created but the models don't declare.

A removed model index is still reported. So `--autogenerate` no longer proposes dropping those tables.

The pre-launch review (`3f8d10cc`) and follow-up tests cover three fixes.
- The 50-photo paper review test checks that `backend/worker.py` closes every download before removing the temporary folder, as Windows requires.
- `B2B-LAUNCH-CHECKLIST.md` listed `j2p20261229` as the migration head. It is now `k1b20270101`.
- `StudentLearningNavigation.test.js` compares the due date against the runner's own timezone. CI now also runs it in UTC+14 and expects `Sep 15`, which proves the next-day case.

Fixed on 1 Jan 2027 (`PROJECT_REVIEW.md` #7 and #8):
- **Battles no longer send the answer key to active players.** Questions arrive without `correct_answer` or `explanation`. `POST /api/submit_battle_answer` with `question_id` and `selected_answer` checks the answer on the server and records it once in `battle_answers`. Only then does it return that question's key. A retry returns the locked answer. Speed-mode ties use server timestamps from each player's recorded start (`challenger_started_at`, `opponent_started_at`). The server also rejects answers after the time limit, after a Sudden Death miss, and late Blitz answers. A reload resumes from the recorded answers and the server clock.
- **Notifications reach users on any worker.** `services/websocket_manager.py` keeps several sockets per user and relays messages between workers over Redis pub/sub. Each worker records presence in Redis with a heartbeat. Without Redis, delivery stays inside each worker.

---

## 1. Before going live (must do)

- [ ] **Set `SSO_ENCRYPTION_KEY` in production**, using the same stable Fernet key on every instance. Without it, saving school sign-in or Canvas settings fails with an error.
  Generate: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
- [ ] **Confirm `ENVIRONMENT=production` on every backend instance.** `backend/services/school_sso.py` enforces the key above only in production. If `ENVIRONMENT` is missing, it quietly encrypts with a key derived from `SECRET_KEY`. Production mode also rejects SQLite and enables the production security settings.
- [ ] Set the other production environment variables listed in checklist §1.2: `ADMIN_EMAILS`, `SSO_REDIRECT_BASE_URL`, `PUBLIC_API_URL`, `CANVAS_ALLOWED_HOSTS` (only for Canvas sites outside instructure.com), SMTP, school billing and OCR.
- [ ] Add these Stripe webhook events to `https://api.cerbyl.com/api/subscription/webhook`:
  - [ ] `checkout.session.completed`
  - [ ] `checkout.session.async_payment_succeeded`
  - [ ] `checkout.session.async_payment_failed`
  - [ ] `checkout.session.expired`
- [ ] **Deploy the backend before the mobile update goes out.** Pushing `mobile/` to `main` ships an over-the-air update right away (`.github/workflows/mobile-release.yml`). The updated battle screen needs the new `submit_battle_answer`. Older app builds keep working against the new backend, but their in-game highlight can't show the right answer.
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
- [ ] **Quiz battles:** play one battle on web and one on phone. During play, check the browser network tab: no question should include `correct_answer`. Reload mid-battle and check it resumes at the next question with the same clock. Send a challenge and check the invite appears for an opponent connected to another worker.

## 3. Decisions needed

- [ ] **Row 88 ("Turn a saved Study paper into a class quiz"):** drop the row, or define what a Study paper is. Generated Question Bank papers already import as a checkpoint.

## 4. Say this plainly in pitches and business meetings

- Only **Canvas** grade sync exists. Moodle, Google Classroom and LTI 1.3 are not built.
- School sign-in supports **OpenID Connect only** (Entra, Google, Okta). Some older university systems need SAML, which isn't supported.
- The AI policy check catches pasted and reordered assignment text, but **rewording can get around it**, and it doesn't cover other AI tools.
- On mobile, the School screen covers daily use. Submitting work, grading and editing still open the web pages.
- Invitation emails for 3 or more people are queued. If delivery hasn't been confirmed after 15 minutes, check with the recipient before resending, because resending makes the old link stop working.

## 5. Test and tooling improvements

- [x] Combine the two Analytics loading tests into one that checks the initial loading message and the loaded page without a 100 ms deadline.
- [x] Run the Redis queue tests on Ubuntu in the [Product trust regressions workflow](.github/workflows/test-product-trust.yml).
- [x] Remove the remaining wall-clock limits in `Analytics.test.js`. The parallel-request test now counts requests in flight instead of timing them.
- [x] Prove the next-day deadline case: `test-frontend.yml` runs `StudentLearningNavigation.test.js` with `TZ=Pacific/Kiritimati` and expects `Sep 15`.
- [x] Add an `include_object` filter to `backend/alembic/env.py` and run `alembic upgrade head` plus `alembic check` in the `trust` CI job.
- [x] Type-check mobile on pull requests (`.github/workflows/test-mobile.yml`). Before this, `mobile-release.yml` only checked after a push to `main`.
- [x] Run the battle and websocket tests in CI. `test_websocket_relay_redis.py` runs in the `redis-queue` job against a real Redis server.
- [x] AI audit fixes: conversions sample long sources fairly instead of cutting at 4,000 characters, and report coverage. The dead `/api/context/community` client call is removed. Question "PDF" export now returns a real PDF.
- [ ] Still open from `AI_FEATURE_AUDIT_2026-09-11.md`: question-to-note ignores the format selector, some conversion options aren't forwarded, and historical weakness data has incomplete provenance.
- [ ] `cerbyl_hs_mode_session.md` (11.9 MB sample session) is tracked at the repo root and makes every clone bigger. Move it out of the repo if nothing needs it.
