# Classroom study assignments

## Run a class

1. In **Company workspace**, open a class, add students, then assign the teacher.
2. As that teacher, open **My classes → Study assignments**. Check the selected cohort. Choose **Upload resource** to publish a file, **My library** to copy an existing personal item, or **Write my own**. Publishing the file makes it available immediately. The assignment stays private through editing and review.
3. For a published resource, choose notes, flashcards, a learning path, or a quiz. Set the topic and select **Generate draft with AI**. Review the source and correct any errors. Save the draft before navigating away. Select **Review assignment**, verify the class and deadline, check the confirmation box, then assign.
4. As an enrolled student, open **My learning → Today**. Study activities remember completed steps. Quizzes open in **Practice** and show the first score, explanations, sources and a retry for missed questions. **Save a private copy** creates a personal note, flashcard set or path.
5. From the assignment, select **Ask Course Tutor** to use the activity and linked source. From the class, use **Course Tutor** to choose specific resources. Class conversations remain tied to the signed-in account and access is checked again for each question.
6. As the teacher, open **View class results**. As the owner, open **Centre report → View results**. First attempts, retries and estimated written scores stay separate. The centre counts each learner once across active classes. Each assignment counts once for every active learner in that class.

## Content and access

The personal tools keep their own endpoints. **All tools** links to 28 destinations. Class reporting reads class progress, responses and submitted work. It does not read students’ private drafts or conversations.

The teacher library can copy notes, flashcard sets, Question Bank sets, learning paths, Knowledge Maps, ready ContextHub documents, Study materials, Study papers and Slides. Maps become ordered steps. Documents and decks use extracted text. Class quiz import supports up to 20 text-only multiple-choice items with resolvable keys. Figures, missing keys and unsupported question types need teacher review outside the import. The editor displays omitted counts for size and format limits.

Course Tutor accepts up to 20 selected resources. It uses relevant text excerpts, skips unreadable sources and reports when none of the selected material can be read. Image-only scans need a text version. A published version is independent of later changes to the personal original.

## Operations

Apply Alembic through revision `a7b20261225` before starting the updated API and AI worker. Deploy the matching frontend. The existing job queue and provider settings are required for generation. Private manual drafts and review work without generation.

The section API is under `/api/institution/sections/{section_id}`. The main endpoints are `/studio`, `/studio/library`, `/studio/generate`, `/studio/drafts`, `/studio/drafts/{id}/publish`, `/studio/{id}/progress`, `/studio/{id}/copy` and `/tutor`. Published quizzes use the existing checkpoint submission and retry endpoints. Teacher reports use `/api/institution/educator/sections/{section_id}/pilot-report`. Student evidence uses `/api/institution/student/evidence`. The owner report uses `/api/institution/companies/{org_id}/report`.

## Repeat the browser checks

Use a dedicated local demo with seeded Northstar accounts. The tests create class assignments, submissions and a slide deck. Keep its credentials file outside source control. The AI-enabled scenario sends fictional probability exercises to the configured provider and uses its quota.

```sh
REACT_APP_API_URL=/api GENERATE_SOURCEMAP=false npm run build
CERBYL_B2B_DEMO_DIR=/tmp/cerbyl-class-test python backend/scripts/b2b_demo.py --enable-ai --port 4182 --build-dir build
```

With the demo and local Redis on port 6388 running, use a second terminal.

```sh
CERBYL_STUDIO_AI=1 CERBYL_PILOT_URL=http://127.0.0.1:4182 \
CERBYL_PILOT_CREDENTIALS=/tmp/cerbyl-class-test/credentials.json \
CERBYL_PILOT_SCREENSHOTS=artifacts/class-studio \
node_modules/.bin/playwright test e2e/class-studio.spec.js --workers=1
```
