import asyncio
import json
import random
import logging
from datetime import datetime, timezone, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Body
from sqlalchemy import and_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

import models
from database import get_db
from deps import get_current_user, call_ai_async, get_user_by_username, get_user_by_email, verify_token
from services.ai_json_parser import parse_json_array_response
from services.battle_rules import (
    answer_deadline,
    blitz_question_expired,
    mark_participant_started,
    participant_completed,
    participant_started_at,
    prepare_generated_questions,
    public_question,
    score_participant,
    seconds_remaining,
    winner_id_for_battle,
)
from services.websocket_manager import manager, notify_battle_challenge, notify_battle_accepted, notify_battle_declined, notify_battle_started, notify_battle_completed

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["battles"])

class _KeyedLock:
    __slots__ = ("lock", "refcount")

    def __init__(self):
        self.lock = asyncio.Lock()
        self.refcount = 0


QUESTION_GENERATION_LOCKS: dict[int, _KeyedLock] = {}
VALID_BATTLE_MODES = {"classic", "speed", "blitz", "sudden_death"}
VALID_BATTLE_DIFFICULTIES = {"beginner", "intermediate", "advanced"}


def _reserve_generation_lock(lock_key: int) -> _KeyedLock:
    entry = QUESTION_GENERATION_LOCKS.get(lock_key)
    if entry is None:
        entry = _KeyedLock()
        QUESTION_GENERATION_LOCKS[lock_key] = entry
    entry.refcount += 1
    return entry


def _release_generation_lock(lock_key: int, entry: "_KeyedLock") -> None:
    """Releases the lock and, once no other coroutine is still holding a
    reference to this entry, evicts it so QUESTION_GENERATION_LOCKS doesn't
    grow forever with one entry per battle_id ever generated."""
    entry.lock.release()
    entry.refcount -= 1
    if entry.refcount <= 0 and QUESTION_GENERATION_LOCKS.get(lock_key) is entry:
        del QUESTION_GENERATION_LOCKS[lock_key]


def _build_question_from_answer_snapshot(answer: dict, index: int) -> Optional[dict]:
    if not isinstance(answer, dict):
        return None

    question_text = str(answer.get("question") or "").strip()
    options = answer.get("options")
    if isinstance(options, str):
        options = _safe_json_list(options)

    if not question_text or not isinstance(options, list) or not options:
        return None

    try:
        correct_answer = int(answer.get("correct_answer", 0))
    except (TypeError, ValueError):
        correct_answer = 0

    correct_answer = max(0, min(correct_answer, len(options) - 1))

    return {
        "id": answer.get("question_id") or index,
        "question": question_text,
        "options": [str(option) for option in options],
        "correct_answer": correct_answer,
        "explanation": str(answer.get("explanation") or ""),
    }


def _question_snapshots_from_answers(*answer_lists: list) -> list[dict]:
    snapshots = []
    seen_questions = set()

    for answers in answer_lists:
        if not isinstance(answers, list):
            continue

        for index, answer in enumerate(answers):
            snapshot = _build_question_from_answer_snapshot(answer, index)
            if not snapshot:
                continue

            key = (snapshot["question"], json.dumps(snapshot["options"], sort_keys=True))
            if key in seen_questions:
                continue
            seen_questions.add(key)
            snapshots.append(snapshot)

    return snapshots


def _safe_json_list(value) -> list:
    if isinstance(value, list):
        return value
    if not isinstance(value, str) or not value.strip():
        return []


    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


@router.post("/create_quiz_battle")
async def create_quiz_battle(
    payload: dict = Body(...),
    username: str = Depends(verify_token),
    db: Session = Depends(get_db)
):
    try:
        current_user = get_user_by_username(db, username) or get_user_by_email(db, username)
        if not current_user:
            raise HTTPException(status_code=404, detail="User not found")

        opponent_id = payload.get("opponent_id")
        subject = str(payload.get("subject") or "").strip()
        instructions = str(payload.get("instructions") or "").strip()
        difficulty = str(payload.get("difficulty", "intermediate")).lower()
        game_mode = str(payload.get("game_mode", "classic")).lower()
        try:
            question_count = int(payload.get("question_count", 10))
            time_limit = int(payload.get("time_limit_seconds", 300))
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Question count and time limit must be numbers")

        if not opponent_id or not subject:
            raise HTTPException(status_code=400, detail="opponent_id and subject are required")
        if len(subject) > 100:
            raise HTTPException(status_code=400, detail="Subject must be 100 characters or fewer")
        if len(instructions) > 300:
            raise HTTPException(status_code=400, detail="Instructions must be 300 characters or fewer")
        if difficulty not in VALID_BATTLE_DIFFICULTIES:
            raise HTTPException(status_code=400, detail="Unsupported battle difficulty")
        if game_mode not in VALID_BATTLE_MODES:
            raise HTTPException(status_code=400, detail="Unsupported battle mode")
        if not 5 <= question_count <= 20:
            raise HTTPException(status_code=400, detail="Question count must be between 5 and 20")

        expected_mode_time = {
            "blitz": question_count * 15,
            "sudden_death": question_count * 30,
            "speed": 300,
        }.get(game_mode)
        if expected_mode_time is not None:
            time_limit = expected_mode_time
        elif time_limit not in {120, 300, 600, 900}:
            raise HTTPException(status_code=400, detail="Unsupported Classic time limit")

        friendship = db.query(models.Friendship).filter(
            and_(
                models.Friendship.user_id == current_user.id,
                models.Friendship.friend_id == opponent_id
            )
        ).first()

        if not friendship:
            raise HTTPException(status_code=400, detail="Can only battle with friends")

        battle = models.QuizBattle(
            challenger_id=current_user.id,
            opponent_id=opponent_id,
            subject=subject,
            instructions=instructions or None,
            difficulty=difficulty,
            question_count=question_count,
            time_limit_seconds=time_limit,
            game_mode=game_mode,
            expires_at=datetime.now(timezone.utc) + timedelta(days=7)
        )

        db.add(battle)
        db.commit()
        db.refresh(battle)

        logger.info(f"Battle created: ID={battle.id}")

        battle_notification = models.Notification(
            user_id=opponent_id,
            title="Quiz Battle Challenge",
            message=f"{current_user.username} has challenged you to a quiz battle on {subject}!",
            notification_type="battle_challenge",
                    source_id=battle.id, action_url=f"/quiz-battles?battle={battle.id}",
            is_read=False
        )
        db.add(battle_notification)
        db.commit()

        your_answers = []
        opponent_answers = []

        battle_data = {
            "id": battle.id,
            "subject": battle.subject,
            "difficulty": battle.difficulty,
            "question_count": battle.question_count,
            "time_limit_seconds": battle.time_limit_seconds,
            "game_mode": battle.game_mode,
            "challenger": {
                "id": current_user.id,
                "username": current_user.username,
                "first_name": current_user.first_name or "",
                "last_name": current_user.last_name or "",
                "picture_url": current_user.picture_url or ""
            },
            "is_challenger": False
        }

        notification_sent = await notify_battle_challenge(opponent_id, battle_data)

        if notification_sent:
            logger.info(f"Notification sent to opponent {opponent_id}")
        else:
            logger.warning(f"Opponent {opponent_id} not connected to WebSocket - notification not sent")


        return {
            "status": "success",
            "battle_id": battle.id,
            "message": "Quiz battle created",
            "notification_sent": notification_sent,
            "opponent_connected": notification_sent
        }

    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        logger.error(f"Error creating battle: {str(e)}")
        db.rollback()
        raise HTTPException(status_code=500, detail="Internal server error")


@router.get("/quiz_battles")
async def get_quiz_battles(
    username: str = Depends(verify_token),
    db: Session = Depends(get_db),
    status: str = Query("active", pattern="^(pending|active|completed|all)$")
):
    try:
        current_user = get_user_by_username(db, username) or get_user_by_email(db, username)
        if not current_user:
            raise HTTPException(status_code=404, detail="User not found")

        query = db.query(models.QuizBattle).options(
            joinedload(models.QuizBattle.challenger),
            joinedload(models.QuizBattle.opponent),
        ).filter(
            (models.QuizBattle.challenger_id == current_user.id) |
            (models.QuizBattle.opponent_id == current_user.id)
        )

        if status != "all":
            query = query.filter(models.QuizBattle.status == status)

        battles = query.order_by(models.QuizBattle.created_at.desc()).all()

        result = []
        for battle in battles:
            is_challenger = battle.challenger_id == current_user.id
            opponent = battle.opponent if is_challenger else battle.challenger

            result.append({
                "id": battle.id,
                "opponent": {
                    "id": opponent.id,
                    "username": opponent.username,
                    "first_name": opponent.first_name or "",
                    "last_name": opponent.last_name or "",
                    "picture_url": opponent.picture_url or ""
                },
                "subject": battle.subject,
                "instructions": battle.instructions or "",
                "difficulty": battle.difficulty,
                "status": battle.status,
                "question_count": battle.question_count,
                "time_limit_seconds": battle.time_limit_seconds,
                "game_mode": getattr(battle, "game_mode", "classic"),
                "question_quality_version": getattr(battle, "question_quality_version", 0),
                "your_score": battle.challenger_score if is_challenger else battle.opponent_score,
                "opponent_score": battle.opponent_score if is_challenger else battle.challenger_score,
                "your_completed": battle.challenger_completed if is_challenger else battle.opponent_completed,
                "opponent_completed": battle.opponent_completed if is_challenger else battle.challenger_completed,
                "is_challenger": is_challenger,
                "your_result": (
                    "win" if winner_id_for_battle(battle) == current_user.id
                    else "loss" if winner_id_for_battle(battle) is not None
                    else "draw" if battle.status == "completed"
                    else None
                ),
                "created_at": battle.created_at.isoformat() + "Z",
                "expires_at": battle.expires_at.isoformat() + "Z" if battle.expires_at else None
            })

        return {"battles": result}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching quiz battles: {str(e)}")
        raise HTTPException(status_code=500, detail="Internal server error")


@router.post("/complete_quiz_battle")
async def complete_quiz_battle(
    payload: dict = Body(...),
    username: str = Depends(verify_token),
    db: Session = Depends(get_db)
):
    try:
        current_user = get_user_by_username(db, username) or get_user_by_email(db, username)
        if not current_user:
            raise HTTPException(status_code=404, detail="User not found")

        battle_id = payload.get("battle_id")
        answers = payload.get("answers", [])

        if not battle_id:
            raise HTTPException(status_code=400, detail="battle_id is required")

        battle = db.query(models.QuizBattle).filter(
            models.QuizBattle.id == battle_id
        ).first()

        if not battle:
            raise HTTPException(status_code=404, detail="Battle not found")

        if current_user.id not in (battle.challenger_id, battle.opponent_id):
            raise HTTPException(status_code=403, detail="You are not a participant in this battle")

        is_challenger = battle.challenger_id == current_user.id
        if (is_challenger and battle.challenger_completed) or (not is_challenger and battle.opponent_completed):
            raise HTTPException(status_code=409, detail="Your battle result has already been submitted")

        questions = db.query(models.BattleQuestion).filter(
            models.BattleQuestion.battle_id == battle_id
        ).order_by(models.BattleQuestion.id).all()
        if not questions:
            raise HTTPException(status_code=409, detail="Battle questions must be generated before submitting")

        recorded = {
            row.question_id: (row.selected_answer, row.answered_at)
            for row in db.query(models.BattleAnswer).filter(
                models.BattleAnswer.battle_id == battle.id,
                models.BattleAnswer.user_id == current_user.id,
            )
        }
        try:
            score, verified_answers = score_participant(
                questions,
                recorded,
                answers,
                getattr(battle, "game_mode", "classic"),
                participant_started_at(battle, current_user.id),
                datetime.now(timezone.utc),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        if is_challenger:
            battle.challenger_score = score
            battle.challenger_completed = True
            battle.challenger_answers = json.dumps(verified_answers)
        else:
            battle.opponent_score = score
            battle.opponent_completed = True
            battle.opponent_answers = json.dumps(verified_answers)

        opponent_id = battle.opponent_id if is_challenger else battle.challenger_id

        is_tie = False
        winner_id = None
        if battle.challenger_completed and battle.opponent_completed:
            battle.status = "completed"
            battle.completed_at = datetime.now(timezone.utc)
            winner_id = winner_id_for_battle(battle)
            is_tie = winner_id is None
            total_questions = battle.question_count or 10

            if is_tie:
                tie_percentage = round((battle.challenger_score / total_questions) * 100) if total_questions > 0 else 0
                for participant, opponent in (
                    (battle.challenger, battle.opponent),
                    (battle.opponent, battle.challenger),
                ):
                    db.add(models.Notification(
                        user_id=participant.id,
                        title="Battle Tied",
                        message=f"It's a tie against {opponent.username}! You both scored {battle.challenger_score}/{total_questions} ({tie_percentage}%).",
                        notification_type="battle_tied",
                    source_id=battle.id, action_url=f"/quiz-battle/{battle.id}"
                    ))
            else:
                winner = battle.challenger if winner_id == battle.challenger_id else battle.opponent
                loser = battle.opponent if winner_id == battle.challenger_id else battle.challenger

                winner_score = battle.challenger_score if winner_id == battle.challenger_id else battle.opponent_score
                loser_score = battle.opponent_score if winner_id == battle.challenger_id else battle.challenger_score

                activity = models.FriendActivity(
                    user_id=winner_id,
                    activity_type="quiz_battle_won",
                    title="Won Quiz Battle!",
                    description=f"Defeated {loser.username} in {battle.subject}",
                    icon="Swords",
                    activity_data=json.dumps({
                        "winner_score": winner_score,
                        "loser_score": loser_score,
                        "subject": battle.subject
                    })
                )
                db.add(activity)

                winner_percentage = round((winner_score / total_questions) * 100) if total_questions > 0 else 0
                loser_percentage = round((loser_score / total_questions) * 100) if total_questions > 0 else 0

                winner_notification = models.Notification(
                    user_id=winner_id,
                    title="Battle Victory",
                    message=f"You won the quiz battle against {loser.username}! Score: {winner_score}/{total_questions} ({winner_percentage}%)",
                    notification_type="battle_won",
                    source_id=battle.id, action_url=f"/quiz-battle/{battle.id}"
                )
                db.add(winner_notification)

                loser_notification = models.Notification(
                    user_id=loser.id,
                    title="Battle Complete",
                    message=f"Good effort! You scored {loser_score}/{total_questions} ({loser_percentage}%) against {winner.username}. Practice and challenge them again!",
                    notification_type="battle_lost",
                    source_id=battle.id, action_url=f"/quiz-battle/{battle.id}"
                )
                db.add(loser_notification)
        elif battle.status == "pending":
            battle.status = "active"
            battle.started_at = datetime.now(timezone.utc)

        db.commit()

        await manager.send_personal_message({
            "type": "battle_opponent_completed",
            "battle_id": battle.id,
            "opponent_completed": True
        }, opponent_id)

        if battle.challenger_completed and battle.opponent_completed:
            await notify_battle_completed(
                [battle.challenger_id, battle.opponent_id],
                battle.id,
                winner_id
            )

        return {
            "status": "success",
            "battle_status": battle.status,
            "message": "Score submitted",
            "both_completed": battle.challenger_completed and battle.opponent_completed
        }

    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        logger.error(f"Error completing quiz battle: {str(e)}")
        db.rollback()
        raise HTTPException(status_code=500, detail="Internal server error")


@router.post("/create_challenge")
async def create_challenge(
    payload: dict = Body(...),
    username: str = Depends(verify_token),
    db: Session = Depends(get_db)
):
    try:
        current_user = get_user_by_username(db, username) or get_user_by_email(db, username)
        if not current_user:
            raise HTTPException(status_code=404, detail="User not found")

        challenge = models.Challenge(
            creator_id=current_user.id,
            title=payload.get("title"),
            description=payload.get("description", ""),
            challenge_type=payload.get("challenge_type"),
            subject=payload.get("subject"),
            target_metric=payload.get("target_metric"),
            target_value=payload.get("target_value"),
            time_limit_minutes=payload.get("time_limit_minutes"),
            starts_at=datetime.now(timezone.utc),
            ends_at=datetime.now(timezone.utc) + timedelta(minutes=payload.get("time_limit_minutes", 60))
        )

        db.add(challenge)
        db.commit()

        return {
            "status": "success",
            "challenge_id": challenge.id
        }

    except Exception as e:
        logger.error(f"Error creating challenge: {str(e)}")
        db.rollback()
        raise HTTPException(status_code=500, detail="Internal server error")


@router.get("/challenges")
async def get_challenges(
    username: str = Depends(verify_token),
    db: Session = Depends(get_db),
    filter_type: str = Query("active", pattern="^(active|completed|my_challenges|all)$")
):
    try:
        current_user = get_user_by_username(db, username) or get_user_by_email(db, username)
        if not current_user:
            raise HTTPException(status_code=404, detail="User not found")

        query = db.query(models.Challenge).options(joinedload(models.Challenge.creator))

        if filter_type == "my_challenges":
            query = query.filter(models.Challenge.creator_id == current_user.id)
        elif filter_type != "all":
            query = query.filter(models.Challenge.status == filter_type)

        challenges = query.order_by(models.Challenge.created_at.desc()).all()

        challenge_ids = [challenge.id for challenge in challenges]
        participations_by_challenge = {}
        if challenge_ids:
            participations = db.query(models.ChallengeParticipation).filter(
                and_(
                    models.ChallengeParticipation.challenge_id.in_(challenge_ids),
                    models.ChallengeParticipation.user_id == current_user.id
                )
            ).all()
            participations_by_challenge = {p.challenge_id: p for p in participations}

        result = []
        for challenge in challenges:
            participation = participations_by_challenge.get(challenge.id)

            result.append({
                "id": challenge.id,
                "creator": {
                    "id": challenge.creator.id,
                    "username": challenge.creator.username,
                    "first_name": challenge.creator.first_name or "",
                    "last_name": challenge.creator.last_name or ""
                },
                "title": challenge.title,
                "description": challenge.description or "",
                "challenge_type": challenge.challenge_type,
                "subject": challenge.subject or "",
                "target_metric": challenge.target_metric,
                "target_value": challenge.target_value,
                "time_limit_minutes": challenge.time_limit_minutes,
                "status": challenge.status,
                "participant_count": challenge.participant_count,
                "is_participating": participation is not None,
                "user_progress": participation.progress if participation else 0,
                "user_completed": participation.completed if participation else False,
                "created_at": challenge.created_at.isoformat() + "Z",
                "ends_at": challenge.ends_at.isoformat() + "Z" if challenge.ends_at else None
            })

        return {"challenges": result}

    except Exception as e:
        logger.error(f"Error fetching challenges: {str(e)}")
        raise HTTPException(status_code=500, detail="Internal server error")


@router.post("/join_challenge")
async def join_challenge(
    payload: dict = Body(...),
    username: str = Depends(verify_token),
    db: Session = Depends(get_db)
):
    try:
        current_user = get_user_by_username(db, username) or get_user_by_email(db, username)
        if not current_user:
            raise HTTPException(status_code=404, detail="User not found")

        challenge_id = payload.get("challenge_id")
        if not challenge_id:
            raise HTTPException(status_code=400, detail="challenge_id is required")

        existing = db.query(models.ChallengeParticipation).filter(
            and_(
                models.ChallengeParticipation.challenge_id == challenge_id,
                models.ChallengeParticipation.user_id == current_user.id
            )
        ).first()

        if existing:
            raise HTTPException(status_code=400, detail="Already participating in this challenge")

        participation = models.ChallengeParticipation(
            challenge_id=challenge_id,
            user_id=current_user.id
        )

        db.add(participation)

        challenge = db.query(models.Challenge).filter(models.Challenge.id == challenge_id).first()
        if challenge:
            db.query(models.Challenge).filter(models.Challenge.id == challenge_id).update(
                {models.Challenge.participant_count: models.Challenge.participant_count + 1}
            )
            if challenge.creator_id != current_user.id:
                join_notification = models.Notification(
                    user_id=challenge.creator_id,
                    title="Challenge Joined",
                    message=f"{current_user.username} joined your challenge '{challenge.title}'.",
                    notification_type="challenge_joined",
                    source_id=challenge.id, action_url=f"/challenge/{challenge.id}",
                    is_read=False
                )
                db.add(join_notification)

        db.commit()

        return {"status": "success", "message": "Joined challenge"}

    except Exception as e:
        logger.error(f"Error joining challenge: {str(e)}")
        db.rollback()
        raise HTTPException(status_code=500, detail="Internal server error")


@router.get("/quiz_battle/{battle_id}")
async def get_quiz_battle_detail(
    battle_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    try:
        battle = db.query(models.QuizBattle).filter(
            models.QuizBattle.id == battle_id
        ).first()

        if not battle:
            raise HTTPException(status_code=404, detail="Battle not found")

        if battle.challenger_id != current_user.id and battle.opponent_id != current_user.id:
            raise HTTPException(status_code=403, detail="Not authorized to view this battle")

        questions = db.query(models.BattleQuestion).filter(
            models.BattleQuestion.battle_id == battle_id
        ).order_by(models.BattleQuestion.id).all()

        # The answer key is only shown once this participant has finished.
        reveal = participant_completed(battle, current_user.id) or battle.status == "completed"
        question_list = [public_question(q, reveal) for q in questions]
        if questions and not reveal and battle.status in ("pending", "active"):
            if mark_participant_started(battle, current_user.id, datetime.now(timezone.utc)):
                db.commit()

        is_challenger = battle.challenger_id == current_user.id

        try:
            opponent_id = battle.opponent_id if is_challenger else battle.challenger_id
            opponent = db.query(models.User).filter(models.User.id == opponent_id).first()
            if not opponent:
                raise HTTPException(status_code=404, detail="Opponent not found")
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error getting opponent: {str(e)}")
            raise HTTPException(status_code=500, detail="Error loading battle opponent")

        your_answers = []
        opponent_answers = []

        battle_data = {
            "id": battle.id,
            "subject": battle.subject,
            "instructions": battle.instructions or "",
            "difficulty": battle.difficulty,
            "status": battle.status,
            "question_count": battle.question_count,
            "time_limit_seconds": battle.time_limit_seconds,
            "game_mode": getattr(battle, "game_mode", "classic"),
            "question_quality_version": getattr(battle, "question_quality_version", 0),
            "your_score": battle.challenger_score if is_challenger else battle.opponent_score,
            "opponent_score": battle.opponent_score if is_challenger else battle.challenger_score,
            "your_completed": battle.challenger_completed if is_challenger else battle.opponent_completed,
            "opponent_completed": battle.opponent_completed if is_challenger else battle.challenger_completed,
            "is_challenger": is_challenger,
            "winner_id": winner_id_for_battle(battle),
            "your_result": (
                "win" if winner_id_for_battle(battle) == current_user.id
                else "loss" if winner_id_for_battle(battle) is not None
                else "draw" if battle.status == "completed"
                else None
            ),
            "opponent": {
                "id": opponent.id,
                "username": opponent.username,
                "first_name": opponent.first_name or "",
                "last_name": opponent.last_name or "",
                "picture_url": opponent.picture_url or ""
            }
        }

        if not reveal:
            # Lets a reloaded session resume after the answers it has already locked in.
            position = {q.id: index for index, q in enumerate(questions)}
            recorded = db.query(models.BattleAnswer).filter(
                models.BattleAnswer.battle_id == battle.id,
                models.BattleAnswer.user_id == current_user.id,
            ).all()
            by_id = {q.id: q for q in questions}
            battle_data["your_progress"] = [
                _checked_answer_payload(by_id[row.question_id], row)
                for row in sorted(recorded, key=lambda r: position.get(r.question_id, 0))
                if row.question_id in by_id
            ]
            battle_data["time_remaining_seconds"] = seconds_remaining(
                battle, current_user.id, datetime.now(timezone.utc)
            )

        if battle.challenger_completed and battle.opponent_completed:
            try:
                your_answers_raw = battle.challenger_answers if is_challenger else battle.opponent_answers
                opponent_answers_raw = battle.opponent_answers if is_challenger else battle.challenger_answers
                your_answers = json.loads(your_answers_raw) if your_answers_raw else []
                opponent_answers = json.loads(opponent_answers_raw) if opponent_answers_raw else []
                battle_data["your_answers"] = your_answers
                battle_data["opponent_answers"] = opponent_answers
            except Exception:
                pass

        if not question_list:
            question_list = _question_snapshots_from_answers(your_answers, opponent_answers)

        return {
            "battle": battle_data,
            "questions": question_list
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting battle detail: {str(e)}")
        raise HTTPException(status_code=500, detail="Internal server error")


@router.post("/generate_battle_questions")
async def generate_battle_questions(
    payload: dict,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    try:
        battle_id = payload.get("battle_id")
        battle = db.query(models.QuizBattle).filter(
            models.QuizBattle.id == battle_id
        ).first()

        if not battle:
            raise HTTPException(status_code=404, detail="Battle not found")

        if battle.challenger_id != current_user.id and battle.opponent_id != current_user.id:
            raise HTTPException(status_code=403, detail="Not authorized")

        subject = battle.subject
        instructions = (battle.instructions or "").strip()
        difficulty = battle.difficulty
        question_count = battle.question_count
        game_mode = getattr(battle, "game_mode", "classic")

        lock_key = int(battle_id)
        generation_lock_entry = _reserve_generation_lock(lock_key)
        generation_lock_acquired = False
        await generation_lock_entry.lock.acquire()
        generation_lock_acquired = True

        existing = db.query(models.BattleQuestion).filter(
            models.BattleQuestion.battle_id == battle_id
        ).first()

        reveal = participant_completed(battle, current_user.id) or battle.status == "completed"

        if existing:
            questions = db.query(models.BattleQuestion).filter(
                models.BattleQuestion.battle_id == battle_id
            ).order_by(models.BattleQuestion.id).all()
            if not reveal and mark_participant_started(battle, current_user.id, datetime.now(timezone.utc)):
                db.commit()

            _release_generation_lock(lock_key, generation_lock_entry)
            generation_lock_acquired = False
            return {"questions": [public_question(q, reveal) for q in questions]}

        difficulty_profiles = {
            "beginner": {
                "label": "BEGINNER / EASY",
                "description": (
                    "Ask direct recall and basic concept questions. Use familiar wording, "
                    "avoid obscure details, and make distractors clearly wrong to a learner "
                    "who understands the topic basics."
                ),
            },
            "intermediate": {
                "label": "INTERMEDIATE / MEDIUM",
                "description": (
                    "Ask applied understanding questions. Include cause-effect, chronology, "
                    "comparisons, and moderately plausible distractors that require more than "
                    "memorizing a single fact."
                ),
            },
            "advanced": {
                "label": "ADVANCED / HARD",
                "description": (
                    "Ask high-quality analytical questions. Require nuanced reasoning, "
                    "context, consequences, historiographical or conceptual distinctions, "
                    "and strong plausible distractors. Avoid simple one-fact recall."
                ),
            },
        }
        difficulty_profile = difficulty_profiles.get(difficulty, difficulty_profiles["intermediate"])
        mode_profiles = {
            "classic": "Use balanced stems that reward knowledge and careful reasoning.",
            "speed": "Keep stems and options concise enough to scan quickly; avoid lengthy calculations or trick wording.",
            "blitz": "Every item must be answerable in about 15 seconds by a prepared learner. Prefer crisp recall or one-step application.",
            "sudden_death": "Order questions from confidently answerable to increasingly discriminating; never rely on ambiguity or trivia traps.",
        }

        instructions_block = (
            f"\nAdditional instructions from the challenger (follow these unless they conflict "
            f"with the difficulty or mode rules above): {instructions}\n"
            if instructions else ""
        )

        prompt = f"""Generate exactly {question_count} multiple choice questions about {subject}.
Difficulty target: {difficulty_profile["label"]}.
Difficulty rules: {difficulty_profile["description"]}
Battle mode: {game_mode}.
Mode rules: {mode_profiles[game_mode]}
{instructions_block}
Return ONLY a valid JSON array with this exact structure:
[
  {{
    "question": "Question text here?",
    "options": ["Option A", "Option B", "Option C", "Option D"],
    "correct_answer": 0,
    "correct_answer_text": "Option A",
    "difficulty": "{difficulty}",
    "explanation": "Brief explanation of the correct answer"
  }}
]

Requirements:
- Each question must have exactly 4 options
- correct_answer must be 0, 1, 2, or 3 (index of the correct option)
- correct_answer_text must exactly equal options[correct_answer]
- Every question MUST match the requested difficulty target: {difficulty_profile["label"]}
- Include "difficulty": "{difficulty}" on every question
- Questions should be clear and unambiguous
- Do not repeat the same question stem with slightly different options
- Distractors must be plausible, but exactly one option must be clearly correct
- Explanations should be concise (1-2 sentences)
- Make questions engaging and educational
- Return ONLY the JSON array, no additional text"""

        content = await call_ai_async(prompt, max_tokens=4000, temperature=0.7)

        if content.startswith("```json"):
            content = content[7:]
        if content.startswith("```"):
            content = content[3:]
        if content.endswith("```"):
            content = content[:-3]
        content = content.strip()

        questions_data = parse_json_array_response(content)
        questions_data = prepare_generated_questions(questions_data, question_count, difficulty)

        saved_questions = []
        for q_data in questions_data:
            battle_question = models.BattleQuestion(
                battle_id=battle_id,
                question=str(q_data.get("question") or "").strip(),
                options=json.dumps(q_data["options"]),
                correct_answer=q_data["correct_answer"],
                explanation=q_data.get("explanation", "")
            )
            db.add(battle_question)
            db.flush()
            saved_questions.append(public_question(battle_question, reveal))

        now = datetime.now(timezone.utc)
        if battle.status == "pending":
            battle.status = "active"
            battle.started_at = now
        if not reveal:
            mark_participant_started(battle, current_user.id, now)
        battle.question_quality_version = 1

        db.commit()

        _release_generation_lock(lock_key, generation_lock_entry)
        generation_lock_acquired = False
        return {"questions": saved_questions}

    except json.JSONDecodeError as e:
        if locals().get("generation_lock_acquired"):
            _release_generation_lock(lock_key, generation_lock_entry)
        logger.error(f"JSON decode error: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to parse AI response")
    except HTTPException:
        if locals().get("generation_lock_acquired"):
            _release_generation_lock(lock_key, generation_lock_entry)
        db.rollback()
        raise
    except Exception as e:
        if locals().get("generation_lock_acquired"):
            _release_generation_lock(lock_key, generation_lock_entry)
        db.rollback()
        logger.error(f"Error generating battle questions: {str(e)}")
        raise HTTPException(status_code=500, detail="Internal server error")


@router.get("/challenge/{challenge_id}")
async def get_challenge_detail(
    challenge_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    try:
        challenge = db.query(models.Challenge).filter(
            models.Challenge.id == challenge_id
        ).first()

        if not challenge:
            raise HTTPException(status_code=404, detail="Challenge not found")

        participation = db.query(models.ChallengeParticipation).filter(
            and_(
                models.ChallengeParticipation.challenge_id == challenge_id,
                models.ChallengeParticipation.user_id == current_user.id
            )
        ).first()

        if not participation:
            raise HTTPException(status_code=403, detail="Not participating in this challenge")

        questions = db.query(models.ChallengeQuestion).filter(
            models.ChallengeQuestion.challenge_id == challenge_id
        ).all()

        question_list = []
        for q in questions:
            question_list.append({
                "id": q.id,
                "question": q.question,
                "options": _safe_json_list(q.options),
                "correct_answer": q.correct_answer,
                "explanation": q.explanation
            })

        return {
            "challenge": {
                "id": challenge.id,
                "title": challenge.title,
                "description": challenge.description,
                "challenge_type": challenge.challenge_type,
                "subject": challenge.subject,
                "target_metric": challenge.target_metric,
                "target_value": challenge.target_value,
                "time_limit_minutes": challenge.time_limit_minutes,
                "status": challenge.status,
                "progress": participation.progress,
                "completed": participation.completed
            },
            "questions": question_list
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting challenge detail: {str(e)}")
        raise HTTPException(status_code=500, detail="Internal server error")


@router.post("/generate_challenge_questions")
async def generate_challenge_questions(
    payload: dict,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    try:
        challenge_id = payload.get("challenge_id")
        subject = payload.get("subject", "General Knowledge")
        challenge_type = payload.get("challenge_type", "speed")
        question_count = payload.get("question_count", 10)

        challenge = db.query(models.Challenge).filter(
            models.Challenge.id == challenge_id
        ).first()

        if not challenge:
            raise HTTPException(status_code=404, detail="Challenge not found")

        participation = db.query(models.ChallengeParticipation).filter(
            and_(
                models.ChallengeParticipation.challenge_id == challenge_id,
                models.ChallengeParticipation.user_id == current_user.id
            )
        ).first()

        if not participation:
            raise HTTPException(status_code=403, detail="Not participating in this challenge")

        existing = db.query(models.ChallengeQuestion).filter(
            models.ChallengeQuestion.challenge_id == challenge_id
        ).first()

        if existing:
            questions = db.query(models.ChallengeQuestion).filter(
                models.ChallengeQuestion.challenge_id == challenge_id
            ).all()

            return {
                "questions": [{
                    "id": q.id,
                    "question": q.question,
                    "options": _safe_json_list(q.options),
                    "correct_answer": q.correct_answer,
                    "explanation": q.explanation
                } for q in questions]
            }

        type_descriptions = {
            "speed": "fast-paced questions that can be answered quickly",
            "accuracy": "precise questions requiring careful consideration",
            "topic_mastery": "comprehensive questions testing deep understanding",
            "streak": "progressively challenging questions"
        }

        prompt = f"""Generate exactly {question_count} multiple choice questions about {subject}.
Challenge type: {challenge_type} - {type_descriptions.get(challenge_type, '')}.

Return ONLY a valid JSON array with this exact structure:
[
  {{
    "question": "Question text here?",
    "options": ["Option A", "Option B", "Option C", "Option D"],
    "correct_answer": 0,
    "explanation": "Brief explanation of the correct answer"
  }}
]

Requirements:
- Each question must have exactly 4 options
- correct_answer must be 0, 1, 2, or 3 (index of the correct option)
- Questions should be clear and educational
- Explanations should be concise (1-2 sentences)
- Return ONLY the JSON array, no additional text"""

        content = await call_ai_async(prompt, max_tokens=4000, temperature=0.7)

        if content.startswith("```json"):
            content = content[7:]
        if content.startswith("```"):
            content = content[3:]
        if content.endswith("```"):
            content = content[:-3]
        content = content.strip()

        questions_data = parse_json_array_response(content)
        if not questions_data:
            raise ValueError("AI returned empty or invalid questions list")

        for q_data in questions_data:
            options = q_data.get("options") or []
            if isinstance(options, str):
                options = _safe_json_list(options)
            options = [str(option).strip() for option in options if str(option).strip()]
            if len(options) != 4:
                raise ValueError("AI returned a challenge question without exactly 4 options")
            try:
                correct_index = int(q_data.get("correct_answer", 0))
            except (TypeError, ValueError):
                correct_index = 0
            correct_index = max(0, min(correct_index, len(options) - 1))
            correct_answer_text = options[correct_index]
            random.shuffle(options)
            new_correct_index = options.index(correct_answer_text)
            q_data["options"] = options
            q_data["correct_answer"] = new_correct_index

        saved_questions = []
        for q_data in questions_data:
            challenge_question = models.ChallengeQuestion(
                challenge_id=challenge_id,
                question=q_data["question"],
                options=json.dumps(q_data["options"]),
                correct_answer=q_data["correct_answer"],
                explanation=q_data.get("explanation", "")
            )
            db.add(challenge_question)
            db.flush()

            saved_questions.append({
                "id": challenge_question.id,
                "question": challenge_question.question,
                "options": q_data["options"],
                "correct_answer": challenge_question.correct_answer,
                "explanation": challenge_question.explanation
            })

        db.commit()

        return {"questions": saved_questions}

    except json.JSONDecodeError as e:
        logger.error(f"JSON decode error: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to parse AI response")
    except Exception as e:
        db.rollback()
        logger.error(f"Error generating challenge questions: {str(e)}")
        raise HTTPException(status_code=500, detail="Internal server error")


@router.post("/update_challenge_progress")
async def update_challenge_progress(
    payload: dict,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    try:
        challenge_id = payload.get("challenge_id")
        questions_answered = payload.get("questions_answered", 0)
        accuracy_percentage = payload.get("accuracy_percentage", 0)
        answers = payload.get("answers", [])

        challenge = db.query(models.Challenge).filter(
            models.Challenge.id == challenge_id
        ).first()

        if not challenge:
            raise HTTPException(status_code=404, detail="Challenge not found")

        participation = db.query(models.ChallengeParticipation).filter(
            and_(
                models.ChallengeParticipation.challenge_id == challenge_id,
                models.ChallengeParticipation.user_id == current_user.id
            )
        ).first()

        if not participation:
            raise HTTPException(status_code=404, detail="Participation not found")

        for answer_data in answers:
            battle_answer = models.ChallengeAnswer(
                challenge_id=challenge_id,
                user_id=current_user.id,
                question_id=answer_data["question_id"],
                selected_answer=answer_data["selected_answer"],
                is_correct=answer_data["is_correct"]
            )
            db.add(battle_answer)

        progress = 0
        score = questions_answered if challenge.target_metric == "questions_answered" else accuracy_percentage

        if challenge.target_metric == "questions_answered":
            progress = min((questions_answered / challenge.target_value) * 100, 100)
            participation.score = questions_answered
        elif challenge.target_metric == "accuracy_percentage":
            progress = min((accuracy_percentage / challenge.target_value) * 100, 100)
            participation.score = accuracy_percentage

        participation.progress = progress

        if progress >= 100:
            participation.completed = True
            participation.completed_at = datetime.now(timezone.utc)

            activity = models.FriendActivity(
                user_id=current_user.id,
                activity_type="challenge_completed",
                title=f"Completed Challenge: {challenge.title}",
                description=f"Achieved {progress:.1f}% progress",
                icon="trophy",
                activity_data=json.dumps({
                    "challenge_id": challenge.id,
                    "score": float(score),
                    "progress": float(progress)
                })
            )
            db.add(activity)

            notification = models.Notification(
                user_id=current_user.id,
                title="Challenge Completed",
                message=f"Congratulations! You've completed the challenge '{challenge.title}' with {progress:.0f}% progress!",
                notification_type="challenge_completed",
                    source_id=challenge.id, action_url=f"/challenge/{challenge.id}",
                is_read=False
            )
            db.add(notification)

            if challenge.creator_id != current_user.id:
                creator_notification = models.Notification(
                    user_id=challenge.creator_id,
                    title="Challenge Completed",
                    message=f"{current_user.username} completed your challenge '{challenge.title}'.",
                    notification_type="challenge_completed",
                    source_id=challenge.id, action_url=f"/challenge/{challenge.id}",
                    is_read=False
                )
                db.add(creator_notification)

        db.commit()

        return {
            "message": "Progress updated successfully",
            "progress": progress,
            "completed": participation.completed
        }

    except Exception as e:
        db.rollback()
        logger.error(f"Error updating challenge progress: {str(e)}")
        raise HTTPException(status_code=500, detail="Internal server error")


@router.post("/accept_quiz_battle")
async def accept_quiz_battle(
    payload: dict = Body(...),
    username: str = Depends(verify_token),
    db: Session = Depends(get_db)
):
    try:
        current_user = get_user_by_username(db, username) or get_user_by_email(db, username)
        if not current_user:
            raise HTTPException(status_code=404, detail="User not found")

        battle_id = payload.get("battle_id")
        if not battle_id:
            raise HTTPException(status_code=400, detail="battle_id is required")

        battle = db.query(models.QuizBattle).filter(
            models.QuizBattle.id == battle_id
        ).first()

        if not battle:
            raise HTTPException(status_code=404, detail="Battle not found")

        if battle.opponent_id != current_user.id:
            raise HTTPException(status_code=403, detail="Not authorized")

        if battle.status != "pending":
            raise HTTPException(status_code=400, detail=f"Battle is {battle.status}")

        battle.status = "active"
        battle.started_at = datetime.now(timezone.utc)

        db.commit()
        db.refresh(battle)

        logger.info(f"Battle {battle_id} accepted by user {current_user.id}")

        challenger_name = battle.challenger.first_name or battle.challenger.username
        opponent_name = current_user.first_name or current_user.username

        notification = models.Notification(
            user_id=battle.challenger_id,
            title="Battle Accepted",
            message=f"{opponent_name} accepted your quiz battle challenge. It's on!",
            notification_type="battle_accepted",
                    source_id=battle.id, action_url=f"/quiz-battle/{battle.id}",
            is_read=False
        )
        db.add(notification)

        start_notification = models.Notification(
            user_id=current_user.id,
            title="Battle Started",
            message=f"You're now in a live quiz battle against {challenger_name}. Good luck!",
            notification_type="battle_started",
                    source_id=battle.id, action_url=f"/quiz-battle/{battle.id}",
            is_read=False
        )
        db.add(start_notification)
        db.commit()

        await notify_battle_accepted(battle.challenger_id, battle.id)
        await notify_battle_started([battle.challenger_id, battle.opponent_id], battle.id)

        return {
            "status": "success",
            "message": "Battle accepted!",
            "battle_id": battle.id,
            "redirect_to": f"/quiz-battle/{battle.id}"
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error accepting battle: {str(e)}")
        db.rollback()
        raise HTTPException(status_code=500, detail="Internal server error")


@router.post("/decline_quiz_battle")
async def decline_quiz_battle(
    payload: dict = Body(...),
    username: str = Depends(verify_token),
    db: Session = Depends(get_db)
):
    try:
        current_user = get_user_by_username(db, username) or get_user_by_email(db, username)
        if not current_user:
            raise HTTPException(status_code=404, detail="User not found")

        battle_id = payload.get("battle_id")
        if not battle_id:
            raise HTTPException(status_code=400, detail="battle_id is required")

        battle = db.query(models.QuizBattle).filter(
            models.QuizBattle.id == battle_id
        ).first()

        if not battle:
            raise HTTPException(status_code=404, detail="Battle not found")

        if battle.opponent_id != current_user.id:
            raise HTTPException(status_code=403, detail="Not authorized")

        if battle.status != "pending":
            raise HTTPException(status_code=400, detail=f"Battle is {battle.status}")

        battle.status = "expired"
        battle.completed_at = datetime.now(timezone.utc)

        db.commit()

        logger.info(f"Battle {battle_id} declined by user {current_user.id}")

        opponent_name = f"{current_user.first_name} {current_user.last_name}" if current_user.first_name else current_user.username
        decline_notification = models.Notification(
            user_id=battle.challenger_id,
            title="Battle Declined",
            message=f"{opponent_name} declined your quiz battle challenge.",
            notification_type="battle_declined",
                    source_id=battle.id, action_url=f"/quiz-battles?battle={battle.id}",
            is_read=False
        )
        db.add(decline_notification)
        db.commit()

        await notify_battle_declined(battle.challenger_id, battle.id, opponent_name)

        return {
            "status": "success",
            "message": "Battle declined",
            "battle_id": battle.id
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error declining battle: {str(e)}")
        db.rollback()
        raise HTTPException(status_code=500, detail="Internal server error")


def _checked_answer_payload(question, row) -> dict:
    return {
        "question_id": question.id,
        "selected_answer": row.selected_answer,
        "is_correct": bool(row.is_correct),
        "correct_answer": question.correct_answer,
        "explanation": question.explanation or "",
    }


def _check_battle_answer(db: Session, battle, current_user, payload: dict) -> dict:
    """Check one answer on the server, record it once, then reveal that question's key."""
    if battle.status not in ("pending", "active"):
        raise HTTPException(status_code=409, detail=f"Battle is {battle.status}")
    if participant_completed(battle, current_user.id):
        raise HTTPException(status_code=409, detail="Your battle result has already been submitted")

    questions = db.query(models.BattleQuestion).filter(
        models.BattleQuestion.battle_id == battle.id
    ).order_by(models.BattleQuestion.id).all()
    position = {q.id: index for index, q in enumerate(questions)}
    try:
        question_id = int(payload.get("question_id"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="question_id must be a number")
    question = next((q for q in questions if q.id == question_id), None)
    if question is None:
        raise HTTPException(status_code=404, detail="Question not found in this battle")

    raw_selected = payload.get("selected_answer")
    try:
        selected = -1 if raw_selected is None else int(raw_selected)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="selected_answer must be a number or null")
    if selected < -1 or selected >= len(_safe_json_list(question.options)):
        raise HTTPException(status_code=400, detail="selected answer is outside the available options")

    rows = db.query(models.BattleAnswer).filter(
        models.BattleAnswer.battle_id == battle.id,
        models.BattleAnswer.user_id == current_user.id,
    ).order_by(models.BattleAnswer.answered_at, models.BattleAnswer.id).all()
    existing = next((row for row in rows if row.question_id == question.id), None)
    if existing:
        # Retries return the locked answer. A second choice is never accepted.
        return {**_checked_answer_payload(question, existing), "already_answered": True,
                "question_index": position[question.id]}

    now = datetime.now(timezone.utc)
    mark_participant_started(battle, current_user.id, now)
    deadline = answer_deadline(battle, current_user.id)
    if deadline and now > deadline:
        raise HTTPException(status_code=409, detail="Time is up for this battle. Submit your result.")
    if getattr(battle, "game_mode", "classic") == "sudden_death" and any(not row.is_correct for row in rows):
        raise HTTPException(status_code=409, detail="Sudden death ended after your first incorrect answer.")

    timed_out = blitz_question_expired(battle, current_user.id, rows[-1].answered_at if rows else None, now)
    if timed_out:
        selected = -1
    started = participant_started_at(battle, current_user.id)
    row = models.BattleAnswer(
        battle_id=battle.id,
        user_id=current_user.id,
        question_id=question.id,
        selected_answer=selected,
        is_correct=selected == question.correct_answer,
        time_taken=max(0, int((now - started).total_seconds() * 1000)) if started else None,
        answered_at=now,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        # A concurrent retry recorded this question first.
        db.rollback()
        row = db.query(models.BattleAnswer).filter_by(
            battle_id=battle.id, user_id=current_user.id, question_id=question.id
        ).one()
        return {**_checked_answer_payload(question, row), "already_answered": True,
                "question_index": position[question.id]}

    return {**_checked_answer_payload(question, row), "timed_out": timed_out,
            "question_index": position[question.id]}


@router.post("/submit_battle_answer")
async def submit_battle_answer(
    payload: dict = Body(...),
    username: str = Depends(verify_token),
    db: Session = Depends(get_db)
):
    try:
        current_user = get_user_by_username(db, username) or get_user_by_email(db, username)
        if not current_user:
            raise HTTPException(status_code=404, detail="User not found")

        battle_id = payload.get("battle_id")
        if battle_id is None:
            raise HTTPException(status_code=400, detail="battle_id is required")

        battle = db.query(models.QuizBattle).filter(
            models.QuizBattle.id == battle_id
        ).first()
        if not battle:
            raise HTTPException(status_code=404, detail="Battle not found")
        if current_user.id not in (battle.challenger_id, battle.opponent_id):
            raise HTTPException(status_code=403, detail="You are not a participant in this battle")

        opponent_id = battle.opponent_id if battle.challenger_id == current_user.id else battle.challenger_id

        if "question_id" in payload:
            result = _check_battle_answer(db, battle, current_user, payload)
            if not result.get("already_answered"):
                await manager.send_personal_message({
                    "type": "battle_answer_submitted",
                    "battle_id": battle.id,
                    "question_index": result["question_index"],
                    "is_correct": result["is_correct"],
                    "is_opponent": True,
                }, opponent_id)
            return {"status": "success", **result}

        # Older app builds only report progress for the opponent's live view. The server
        # scores their selections at completion, so this value never affects the result.
        question_index = payload.get("question_index")
        is_correct = payload.get("is_correct")
        if question_index is None or is_correct is None:
            raise HTTPException(status_code=400, detail="Missing required fields")
        await manager.send_personal_message({
            "type": "battle_answer_submitted",
            "battle_id": battle.id,
            "question_index": question_index,
            "is_correct": bool(is_correct),
            "is_opponent": True,
        }, opponent_id)
        return {"status": "success", "message": "Answer submitted"}

    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        logger.error(f"Error submitting answer: {str(e)}")
        raise HTTPException(status_code=500, detail="Internal server error")
