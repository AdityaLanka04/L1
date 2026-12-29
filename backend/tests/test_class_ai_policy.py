"""A class assignment's AI policy also applies in the student's personal AI Chat."""
import asyncio
from datetime import datetime, timedelta

import pytest

from test_b2b_journey import world  # noqa: F401  (pytest fixture; also sets test env)
import models
from services import class_ai_policy

ESSAY = ("Explain how the French Revolution changed the relationship between the monarchy and ordinary citizens, "
         "using at least two primary sources from the reading pack and evaluating their reliability.")
PROBLEMS = ("A ball is thrown vertically upward at 20 metres per second from a cliff 45 metres high. "
            "Calculate the time it takes to hit the sea below and its speed on impact.")


def assignment(c, login, sid, title, description, policy, due=None):
    login(1)
    r = c.post('/api/institution/educator/assignments', json={'section_id': sid, 'title': title, 'description': description, 'ai_policy': policy,
                                                              'due_at': due.isoformat() if due else None})
    assert r.status_code == 201, r.text
    return r.json()['id']


@pytest.fixture
def setup(world):
    db, users, c, login, org, sid, token = world
    essay = assignment(c, login, sid, 'Revolution essay', ESSAY, 'restricted', datetime.utcnow() + timedelta(days=3))
    physics = assignment(c, login, sid, 'Projectile problems', PROBLEMS, 'guided')
    db.expire_all()
    return world, essay, physics


def test_pasted_assignment_text_matches_its_policy(setup):
    (db, users, c, login, org, sid, token), essay, physics = setup
    student = db.get(models.User, users[2].id)
    pasted = 'Can you write this for me? ' + ESSAY
    match = class_ai_policy.check(db, student, pasted)
    assert match.policy == 'restricted' and match.assignment_id == essay and match.course_code == 'MATH101'
    partial = 'how do i calculate the time it takes to hit the sea below and its speed on impact if thrown at 20 metres per second'
    assert class_ai_policy.check(db, student, partial).policy == 'guided'
    # Short topic questions and unrelated work are not caught.
    assert class_ai_policy.check(db, student, 'What was the French Revolution?') is None
    assert class_ai_policy.check(db, student, 'Explain photosynthesis and the light dependent reactions in plants step by step please') is None


def test_policy_ends_after_submission_or_long_after_the_deadline_and_ignores_others(setup):
    (db, users, c, login, org, sid, token), essay, physics = setup
    # Teachers, other students' classes and outsiders are unaffected.
    for index in (1, 3):
        assert class_ai_policy.check(db, db.get(models.User, users[index].id), ESSAY) is None
    db.add(models.Submission(assignment_id=essay, student_id=users[2].id, status='submitted')); db.commit()
    assert class_ai_policy.check(db, db.get(models.User, users[2].id), ESSAY) is None
    db.get(models.Assignment, physics).due_at = datetime.utcnow() - timedelta(days=5); db.commit()
    assert class_ai_policy.check(db, db.get(models.User, users[2].id), PROBLEMS) is None
    # Peer student 4 has not submitted the essay, so it still applies to them.
    assert class_ai_policy.check(db, db.get(models.User, users[4].id), ESSAY).policy == 'restricted'


def _chat(monkeypatch):
    monkeypatch.setenv('GROQ_API_KEY', 'dummy')
    import routes.chat as chat
    return chat


def test_restricted_work_is_refused_without_calling_the_model(setup, monkeypatch):
    (db, users, c, login, org, sid, token), essay, physics = setup
    chat = _chat(monkeypatch)
    student = db.get(models.User, users[2].id)
    session = models.ChatSession(user_id=student.id, title='Homework'); db.add(session); db.commit()

    def never(*a, **k): raise AssertionError('the model must not be called')
    import tutor.graph
    monkeypatch.setattr(tutor.graph, 'get_tutor', never)
    out = asyncio.run(chat.ask_simple(user_id=student.username, question=ESSAY, original_question=ESSAY, chat_id=str(session.id), use_hs_context=True,
                                      context_doc_ids=None, tutor_mode=False, tutor_reply_style='guided', tutor_choice=None, db=db, current_user=student))
    assert out['class_policy'] == {'policy': 'restricted', 'assignment_id': essay, 'title': 'Revolution essay', 'course_code': 'MATH101'}
    assert 'no AI help' in out['answer'] and 'teacher' in out['answer']
    saved = db.query(models.ChatMessage).filter_by(chat_session_id=session.id).one()
    assert saved.user_message == ESSAY and 'no AI help' in saved.ai_response
    out = asyncio.run(chat.ask_ai(user_id=student.username, question='Please answer: ' + ESSAY, chat_id=None, use_hs_context=True, context_doc_ids=None,
                                  tutor_mode=False, tutor_reply_style='guided', tutor_choice=None, db=db, current_user=student))
    assert out['class_policy']['policy'] == 'restricted'
    out = asyncio.run(chat.ask_with_files(user_id=student.username, question=ESSAY, original_question=ESSAY, chat_id=None, use_hs_context=True,
                                          context_doc_ids=None, tutor_mode=False, tutor_reply_style='guided', tutor_choice=None, files=[], db=db, current_user=student))
    assert out['class_policy']['policy'] == 'restricted'


def test_guided_work_reaches_the_model_with_coaching_instructions(setup, monkeypatch):
    (db, users, c, login, org, sid, token), essay, physics = setup
    chat = _chat(monkeypatch)
    student = db.get(models.User, users[2].id)
    seen = []
    monkeypatch.setattr(chat, '_load_test_fallback_enabled', lambda user: True)
    monkeypatch.setattr(chat, '_load_test_answer', lambda text: seen.append(text) or 'hint')
    asyncio.run(chat.ask_simple(user_id=student.username, question=PROBLEMS, original_question=PROBLEMS, chat_id=None, use_hs_context=True,
                                context_doc_ids=None, tutor_mode=False, tutor_reply_style='guided', tutor_choice=None, db=db, current_user=student))
    assert seen[0].startswith('[Class AI policy: GUIDED]') and 'Do not give the final answer' in seen[0] and seen[0].endswith(PROBLEMS)
    asyncio.run(chat.ask_simple(user_id=student.username, question='What is projectile motion?', original_question=None, chat_id=None, use_hs_context=True,
                                context_doc_ids=None, tutor_mode=False, tutor_reply_style='guided', tutor_choice=None, db=db, current_user=student))
    assert seen[1] == 'What is projectile motion?'


def test_reordered_and_padded_work_still_matches(setup):
    (db, users, *_), essay, physics = setup
    student = db.get(models.User, users[2].id)
    reordered = 'Reliability of two primary sources, relationship of ordinary citizens with monarchy, French Revolution changed how? From reading pack.'
    assert class_ai_policy.check(db, student, reordered).assignment_id == essay
    assert class_ai_policy.check(db, student, ESSAY + ' '.join(str(i) for i in range(100))).assignment_id == essay
    assert class_ai_policy.check(db, student, 'What is the impact of the French Revolution on education?') is None
