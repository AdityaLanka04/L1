# Syllabus and paper workflow

Cerbyl’s `/study` workspace connects syllabus → subject → chapter → private material → practice → feedback → existing AI chat, notes, flashcards and learning paths. It extends the existing product, rather than duplicating those tools.

The supplied screen and architecture PDFs are design references. Their recommendations about publishing, parental workflows and future business operations were not treated as instructions to perform those actions.

## What is implemented

- CBSE Class 10, 2026–27: Mathematics, Science, Social Science and English; source links lead to CBSE’s official curriculum and sample-paper pages. Unit weightages are labelled as unit totals, never per-chapter marks. Assessment caveats are retained.
- The Study syllabus selector offers CBSE Classes 10, 11 and 12, NEET (UG) 2026, and saved custom syllabuses. New accounts choose a syllabus on first visit. The Class 11 and 12 catalogs cover selected academic subjects, and NEET covers Physics, Chemistry and Biology.
- Private custom syllabuses with multiple subjects, chapters and topic support in the API.
- Private PDF, PNG/JPEG, text and structured question imports; 8 MB per source; durable extraction jobs; review of questions, marks, answers and chapter tags; retry states and deduplication.
- Pasted or uploaded chapter notes appear in My material and supply reference context to the bound tutor conversation.
- Paper library, marking-key preview, Unicode PDF export, and exact 20/40/80-mark builders. Bank selection uses a 0/1 subset sum, so marks are not changed and questions are not duplicated. Weak-chapter mode prioritizes recent graded results. AI gaps are generated in bounded batches with answers labelled AI estimates.
- CBSE 80-mark unit-weighted practice matches unit totals. It is explicitly **not a replica of the full official board format**, including internal choices and all section/type constraints. Official papers remain linked resources.
- Timed attempts use server deadlines, automatic/manual saving, reload recovery and idempotent submission. After a deadline, only previously saved answers are accepted.
- Objective answers are checked against reviewed keys. Written responses can receive explicitly labelled AI estimates; missing keys remain ungraded. Chapter percentages use graded marks only.
- Results create native private FlashcardSets from mistakes, native chapter-bound ChatSessions, chapter notes and native LearningPaths. Deleting a native resource does not strand its chapter link. Returning from a native tool restores its syllabus context.
- Existing account daily AI allowance and provider gateway are reused. The previous midnight-IST reset fix is unchanged.

## Shared study context

Open a subject in Study and select **Manage in ContextHub** under Sources. Link an existing private document in My Library or upload one there. Subject links can serve every chapter in the subject. Chapter links label how a source is organised, and the tutor can find relevant passages across the subject. ContextHub shows Study uploads alongside its own library.

Start with **Ask AI tutor** for a syllabus, subject or chapter. The tutor can answer with general knowledge and use relevant passages from uploads when available. Generated notes, flashcards, quizzes, maps and new learning-path lessons use the same scope. A scope breadcrumb returns to Study. Use **Study workspace sources** in the common source picker to select a subject's linked ContextHub files from other supported editors. Practice paper and chapter quiz results contribute to the Weak Areas view.

Alembic revision `e5f20261224` adds the links between private ContextHub documents and study scopes. The demo at port 4177 loads the connected workspace build. The source-link browser test accepts `STUDY_CONTEXT_FIXTURE` as the name of an existing ready document in the isolated demo account.

## Browser demo

Open `http://127.0.0.1:4176/workflow` and click **Open the study workspace**. This loopback-only demo has its own database and account under `.local/study-demo/`; it never reads or writes production student records. The helper demo-session endpoint exists only in the local script, not in the production router.

1. Choose Mathematics → Probability.
2. Download the original sample from the workflow page, upload it, review tags and marking keys, then confirm.
3. Attempt the paper. Choose four wrong answers to see a 12/20 result and a chapter that needs revision. Answers save automatically; reload to verify recovery.
4. Submit, then create mistake flashcards, open the chapter AI tutor or create a learning path.
5. In My syllabus, create another course with your own subjects and chapters. The CBSE syllabus remains available.

Verification: 78 backend checks and two browser workflows passed; one existing database integration check was skipped because it requires a dedicated configured database. The frontend production build passed. The additive migration was tested in both directions.

The completed browser test and screenshots are in `artifacts/study-workflow/`. `live-ai-result.json`, `live-paper-workflow.json` and `live-lesson.json` record actual provider-backed checks, not simulated AI responses. The live PDF workflow includes human-equivalent review of the supplied marking key before confirmation.

## Run locally

Use the existing Python test environment, or an environment with the backend dependencies. The demo also needs uvicorn, reportlab, PyMuPDF, groq, redis and langgraph. Image OCR uses the existing Tesseract installation.

```sh
REACT_APP_API_URL=http://127.0.0.1:4176/api BUILD_PATH=/tmp/cerbyl-study-build GENERATE_SOURCEMAP=false npm run build
redis-server --bind 127.0.0.1 --port 6387 --save '' --appendonly no
.local/support-classifier-venv/bin/python backend/scripts/study_demo.py --enable-ai
```

The Redis command runs in its own terminal. Omit `--enable-ai` for deterministic structured imports, paper assembly and objective scoring without loading provider configuration. AI-generated actions will need configured providers; no fake responses replace unavailable AI.

```sh
.local/support-classifier-venv/bin/python -m pytest backend/tests/test_study_hub.py -q
npx playwright test e2e/study-workflow.spec.js --workers=1 --reporter=line
```

## Production integration

This implementation has not been deployed as part of the study-workspace task. Apply additive Alembic revision `d4e20261215` before starting the updated API and worker, and then publish the frontend build. Seven new tables leave existing account, chat and learning-path records unchanged. The worker adds the `study_workflow` job type and uses the existing delivery/recovery mechanism, with study mutations and fenced job completion in one transaction.

Source files are bounded binary objects stored in the private study table and served only through owner-authenticated downloads. They are never placed in a public static directory. The font bundled for PDF export is Noto Sans, licensed under the included SIL Open Font License.

CBSE source pages: https://cbseacademic.nic.in/curriculum_2027.html and https://cbseacademic.nic.in/SQP_CLASSX_2026-27.html. Catalog entries link their specific curriculum PDFs. Review catalog content against future official revisions before changing the academic year.
