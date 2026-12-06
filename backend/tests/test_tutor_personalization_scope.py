from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tutor.personalization import scope_student_state
from tutor.prompt import build_tutor_prompt
from tutor.state import StudentState
from tutor.graph import _weakness_focus
from tutor.response_policy import response_policy, requested_response_kind


def learner():
    scores = [
        {"label": label, "weakness_score": 100, "attempts": 2, "correct": 0}
        for label in ("k-means clustering", "macroeconomics", "demand and supply", "photosynthesis")
    ]
    return StudentState(
        first_name="Learner", current_subject="Economics", strengths=["Finance"],
        weaknesses=[item["label"] for item in scores],
        weakness_scores=scores, matched_weaknesses=scores,
    )


@pytest.mark.parametrize("question", [
    "What is NEET? How can I prepare for it?",
    "I would like to prepare for NEET",
    "Make a NEET study plan based on my weak areas",
    "Explain biology",
    "Continue",
])
@pytest.mark.parametrize("tutor_mode", [False, True])
def test_unrelated_account_profile_never_enters_subject_prompt(question, tutor_mode):
    student = learner()
    prompt = build_tutor_prompt({
        "student_state": student, "user_input": question,
        "intent": "question", "tutor_mode": tutor_mode,
    })
    for topic in ("k-means clustering", "macroeconomics", "demand and supply", "Finance", "Economics"):
        assert topic not in prompt
    assert len(student.weaknesses) == 4  # No mutation of stored account data.


@pytest.mark.parametrize("question", [
    "How is k-means clustering relevant to NEET?",
    "How does k-means clustering help? I guess you are confused",
    "Why are you bringing up macroeconomics? It is unrelated",
    "I asked about NEET, not k-means clustering",
    "Don't include macroeconomics",
    "What does k-means clustering have to do with my exam?",
    "Why are you bringing up macroeconomics?",
    "Why are you talking about k-means clustering?",
    "Is k-means clustering even relevant here?",
    "NEET preparation, not macroeconomics please.",
])
def test_relevance_challenges_do_not_trigger_remedial_teaching_or_badges(question):
    scoped = scope_student_state(learner(), question)
    assert scoped.matched_weaknesses == []
    assert scoped.weaknesses == []
    assert scoped.current_subject == ""
    prompt = build_tutor_prompt({"student_state": learner(), "user_input": question, "intent": "question"})
    assert "[TRACKED WEAKNESSES" not in prompt
    assert _weakness_focus({"student_state": learner(), "user_input": question, "intent": "question"}) == []


def test_actual_topic_request_keeps_only_matching_evidence():
    scoped = scope_student_state(learner(), "Explain photosynthesis for NEET")
    assert scoped.weaknesses == ["photosynthesis"]
    assert [item["label"] for item in scoped.matched_weaknesses] == ["photosynthesis"]
    assert scoped.current_subject == ""
    prompt = build_tutor_prompt({"student_state": learner(), "user_input": "Explain photosynthesis for NEET"})
    assert "[TRACKED WEAKNESSES" in prompt
    assert "macroeconomics" not in prompt
    assert "Do not announce a weakness score" in prompt


def test_explicit_account_overview_can_still_use_full_profile():
    scoped = scope_student_state(learner(), "What are my weak areas?")
    assert len(scoped.weaknesses) == 4


def test_direct_clustering_lesson_still_gets_relevant_personalization():
    scoped = scope_student_state(learner(), "Teach me k-means clustering")
    assert scoped.weaknesses == ["k-means clustering"]
    focus = _weakness_focus({"student_state": learner(), "user_input": "Teach me k-means clustering"})
    assert [item["topic"] for item in focus] == ["k-means clustering"]


@pytest.mark.parametrize("review", [False, True])
def test_generation_and_review_both_repair_topic_instead_of_teaching_it(review):
    state = {"user_input": "How is k-means clustering relevant to NEET? I asked about NEET preparation.",
             "tutor_mode": True, "tutor_reply_style": "guided", "_review_only": review}
    assert requested_response_kind(state) == "direct"
    policy = response_policy(state)
    assert "RESPONSE KIND: TOPIC CORRECTION" in policy
    assert "Reject and replace a candidate answer" in policy
    assert "CONCEPTUAL EXPLANATION" not in policy
    assert "acknowledge the weak spot in your first sentence" not in policy


def test_explicit_request_for_a_subject_connection_remains_an_explanation():
    state = {"user_input": "How is probability related to genetics?", "tutor_mode": True}
    assert requested_response_kind(state) == "explanation"
    assert "TOPIC CORRECTION" not in response_policy(state)
