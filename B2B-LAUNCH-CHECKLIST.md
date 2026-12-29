# B2B launch checklist

What to do before the school features go live, how to test them with real services, and what is still open.
Last updated: 29 Dec 2026. Feature status lives in `Cerbyl-B2B-Features.xlsx` (200 Yes, 1 No).

---

## 1. Deploy steps (do these in order)

### 1.1 Run the database migrations

The six school migrations below join the class study branch at revision `j0m20261229`. Alembic applies any missing migrations from both branches.

| Revision | Adds |
|---|---|
| `d4g20261226` | Groups (Class 11, NEET…) and `class_sections.group_id` |
| `e5s20261228` | School SSO, verified domains, SCIM tokens |
| `f6i20261228` | Invitation email delivery status |
| `g7t20261229` | Co-teachers and group teachers |
| `h8p20261229` | Online licence payments |
| `i9l20261229` | Canvas connection and grade sync links |
| `j0m20261229` | Joins `i9l20261229` and `a7b20261225` without changing tables |

```bash
cd backend
alembic upgrade head
```

Verify that `alembic current` shows `j0m20261229 (head)`.

### 1.2 Set environment variables

Add these to the production backend environment. All of them are documented in `backend/.env.example`.

| Variable | Needed for | Example / notes |
|---|---|---|
| `ADMIN_EMAILS` | `/admin/schools` operator console | Comma-separated Cerbyl staff emails |
| `SSO_REDIRECT_BASE_URL` | School SSO, links in emails | `https://cerbyl.com` |
| `PUBLIC_API_URL` | SCIM base URL shown to admins | `https://api.cerbyl.com` |
| `SSO_ENCRYPTION_KEY` | Encrypting SSO secrets and Canvas tokens | Optional. Without it the key comes from `SECRET_KEY`, so **rotating `SECRET_KEY` means schools must re-enter SSO secrets and Canvas tokens** |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL` | Invitation emails | Already used for sign-up codes. Without SMTP, owners copy links by hand |
| `SCHOOL_SEAT_PRICE_MINOR` | Online school payments | Per seat per year in the smallest unit, e.g. `120000` = ₹1,200. `0` turns online payment off |
| `SCHOOL_BILLING_CURRENCY` | Online school payments | `inr` |
| `SCHOOL_MIN_SEATS` | Online school payments | `10` |
| `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET` | Online school payments | Already set for personal plans |
| `AI_OCR_ENABLED`, `AI_OCR_MAX_PAGES` | Reading scans and photos | `true`, `40`. Caps AI cost per scanned document |

### 1.3 Stripe dashboard

The existing webhook endpoint `https://api.cerbyl.com/api/subscription/webhook` now also handles school payments. Add these events to it:

- [ ] `checkout.session.completed` (probably already on)
- [ ] `checkout.session.async_payment_succeeded`
- [ ] `checkout.session.async_payment_failed`
- [ ] `checkout.session.expired`

### 1.4 Mobile app

- [ ] Ship a new EAS build so the native **School** screen reaches phones (see `mobile/RELEASING.md`).

---

## 2. Test with real services before telling schools

Every one of these was tested only against a fake in the automated tests. Try each once on staging with a real account.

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
- [ ] Create a Canvas access token on a test course.
- [ ] **LMS** tab → connect. Gradebook → link the course → **Send grades now**.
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

## 3. Known issues (not caused by this work)

- **Frontend test `StudentLearningNavigation` fails.** It failed before these changes too.
- **Backend full-suite collection errors.** `test_ai_workflow_safety` and `test_notification_delivery` replace `sys.modules['deps']` and break later imports. Run test files on their own or in small groups.
- **`test_product_trust` + `test_chat_image_attachments` fail together** (3 tests) but pass separately. This is the same test-isolation problem.
- **The local test environment was missing `langgraph`, `numpy`, `python-pptx` and `PyMuPDF`.** They are in `requirements.txt`; install them in any CI image that runs the backend tests.

---

## 4. Still open / ideas for next

- [ ] **Row 88: "Turn a saved Study paper into a class quiz".** There is no "Study paper" in the product. Either drop the row, or define what a Study paper is first. Generated papers in Question Bank already import as a checkpoint.
- [ ] **Other LMSs.** Only Canvas grade sync exists. Moodle, Google Classroom and LTI 1.3 grade passback are not built.
- [ ] **SAML SSO.** Only OpenID Connect is supported. Entra, Google and Okta all support it, but some older university systems only do SAML.
- [ ] **Mobile depth.** The School screen covers daily use; submitting work, grading and editing still open the web pages.
- [ ] **Fix the test-isolation problems in section 3** so the whole backend suite can run in one go in CI.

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
