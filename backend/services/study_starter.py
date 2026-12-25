"""Reviewed original beginner questions for the Class 10 Probability chapter."""

from fractions import Fraction

from services.study import fail, scope, validate_questions
import models as m


STARTER_CHAPTER = "probability"


def available(syllabus, subject="mathematics", chapter=STARTER_CHAPTER):
    return syllabus.slug == "cbse-10-2026-27" and subject == "mathematics" and chapter == STARTER_CHAPTER


def starter_questions():
    examples = [
        ("A bag contains 3 blue beads and 5 orange beads. One bead is selected at random. What is the probability of orange?", 5, 8),
        ("A fair die is rolled once. What is the probability of a number greater than 4?", 2, 6),
        ("A jar contains 7 identical tickets numbered 1 to 7. One is drawn at random. What is the probability of drawing an even number?", 3, 7),
        ("A spinner has 10 equal sectors. Two are marked with a star. What is the probability of not landing on a star?", 8, 10),
        ("Two fair coins are tossed. What is the probability that the first is heads and the second is tails?", 1, 4),
        ("Two fair dice are rolled. What is the probability that their sum is 3?", 2, 36),
        ("One of the eight letters in NOTEBOOK is selected uniformly at random by position. What is the probability of an O?", 3, 8),
        ("A box has 4 yellow, 3 white, and 2 red tiles. A tile is picked at random. What is the probability that it is yellow or red?", 6, 9),
        ("A fair die is rolled once. What is the probability that the result is either a multiple of 2 or exactly 5?", 4, 6),
        ("Nine tickets are numbered 1 to 9. A ticket is drawn uniformly. What is the probability of a number below 3 or above 7?", 4, 9),
    ]
    questions = []
    for index, (text, favourable, total) in enumerate(examples):
        rates = [Fraction(favourable, total)]
        for count in (total - favourable, favourable + 1, favourable - 1, 1, total):
            rate = Fraction(count, total)
            if rate not in rates and 0 <= rate <= 1:
                rates.append(rate)
            if len(rates) == 4:
                break
        answer = str(rates[0])
        shift = index % 4
        options = [str(rate) for rate in rates[-shift:] + rates[:-shift]] if shift else list(map(str, rates))
        questions.append({
            "text": text, "type": "mcq", "marks": 2, "options": options, "answer": answer,
            "chapter_id": STARTER_CHAPTER, "confidence": 1, "answer_source": "user_reviewed",
            "explanation": f"There are {favourable} favourable outcomes out of {total} equally likely outcomes. The probability is {answer}.",
        })
    return validate_questions(questions, {STARTER_CHAPTER}, reviewed=True)


def open_starter(db, uid, syllabus_id):
    syllabus, subject, _ = scope(db, uid, syllabus_id, "mathematics", STARTER_CHAPTER)
    if not available(syllabus, subject["id"]):
        fail("A reviewed starter paper is not available for this syllabus.", 404)
    title = "Probability · Reviewed starter practice"
    # The profile row serializes repeat clicks for the same learner.
    owned_profile = db.query(m.StudyProfile).filter_by(user_id=uid).with_for_update().first()
    if not owned_profile:
        fail("Choose a syllabus first.")
    paper = db.query(m.StudyPaper).filter_by(user_id=uid, syllabus_id=syllabus_id, source="starter", title=title).first()
    if not paper:
        paper = m.StudyPaper(user_id=uid, syllabus_id=syllabus_id, subject_id=subject["id"],
                             title=title, source="starter", questions=starter_questions(),
                             total_marks=20, duration_minutes=25)
        db.add(paper)
        db.flush()
    return {"paper_id": paper.id}
