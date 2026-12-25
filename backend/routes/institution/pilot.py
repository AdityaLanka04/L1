"""Batch reporting based on recorded submissions and the teacher's answer keys."""

from collections import Counter, defaultdict

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

import models
from database import get_db
from services.access_control import require_account_role
from .helpers import _accessible_section, _display_name
from .learning import utc
from .company import member
from deps import get_current_user

router = APIRouter()


def percent(numerator, denominator):
    return round(100 * numerator / denominator, 1) if denominator else None


@router.get('/educator/sections/{section_id}/pilot-report')
def pilot_report(section_id: int, user=Depends(require_account_role('educator')), db: Session = Depends(get_db)):
    section = _accessible_section(db, section_id, user)
    return section_report(db, section)


def section_report(db, section):
    from .studio import total_steps
    section_id = section.id
    roster = {e.student_id: _display_name(e.student) for e in section.enrollments if e.status == 'active'}
    active = set(roster)
    now = utc()
    assignments = []
    for row in section.assignments:
        if row.status != 'published' or (row.start_at and row.start_at > now):
            continue
        submitted = {s.student_id for s in row.submissions if s.status in {'submitted', 'graded'}}
        assignments.append({
            'id': row.id, 'title': row.title, 'kind': 'coursework', 'due_at': row.due_at,
            'completed': len(submitted & active), 'students': len(active),
            'waiting_for': sorted(roster[student_id] for student_id in active - submitted),
        })

    activities = db.query(models.ClassStudy).filter_by(section_id=section_id, status='published').filter(
        models.ClassStudy.kind != 'quiz').all()
    by_activity = defaultdict(dict)
    for record in db.query(models.ClassStudyProgress).filter(
        models.ClassStudyProgress.study_id.in_([a.id for a in activities]), models.ClassStudyProgress.student_id.in_(active)
    ):
        by_activity[record.study_id][record.student_id] = record
    for activity in activities:
        entries = by_activity[activity.id]
        finished = {uid for uid, item in entries.items() if item.completed_at}
        assignments.append({
            'id': activity.id, 'title': activity.title, 'kind': activity.kind, 'chapter': activity.chapter,
            'due_at': activity.due_at, 'students': len(active), 'completed': len(finished),
            'waiting_for': sorted(roster[uid] for uid in active - finished),
            'progress': [{'student': roster[uid], 'steps': item.steps, 'total': total_steps(activity),
                          'completed_at': item.completed_at} for uid, item in entries.items()],
        })
    checkpoints = db.query(models.LearningCheckpoint).filter_by(section_id=section_id, status='published').order_by(models.LearningCheckpoint.id.desc()).all()
    attempts = db.query(models.CheckpointAttempt, models.CheckpointRetry, models.AIJob).outerjoin(
        models.CheckpointRetry, models.CheckpointRetry.attempt_id == models.CheckpointAttempt.id,
    ).outerjoin(models.AIJob, models.AIJob.id == models.CheckpointAttempt.estimate_job_id).filter(
        models.CheckpointAttempt.checkpoint_id.in_([c.id for c in checkpoints]),
        models.CheckpointAttempt.student_id.in_(active),
    )
    by_checkpoint = defaultdict(list)
    for attempt, retry, job in attempts:
        by_checkpoint[attempt.checkpoint_id].append((attempt, retry, job))

    mistakes, estimates = [], []
    chapters = {}
    for checkpoint in checkpoints:
        records = by_checkpoint[checkpoint.id]
        chapter = chapters.setdefault(checkpoint.concept.strip().casefold(), {
            'chapter': checkpoint.concept, 'answers': 0, 'wrong': 0, 'students': set(), 'students_with_misses': set(),
        })
        assignments.append({
            'id': checkpoint.id, 'title': checkpoint.title, 'chapter': checkpoint.concept, 'kind': 'practice',
            'due_at': checkpoint.due_at, 'completed': len(records), 'students': len(active),
            'waiting_for': sorted(roster[student_id] for student_id in active - {a.student_id for a, _, _ in records}),
            'objective_percent': percent(sum(r['is_correct'] for a, _, _ in records for r in a.results), sum(len(a.results) for a, _, _ in records)),
            'results': [{'student': roster[a.student_id], 'score': a.score_percent, 'submitted_at': a.submitted_at}
                        for a, _, _ in records],
            'retried': sum(retry is not None for _, retry, _ in records),
            'retry_correct': sum(r['is_correct'] for _, retry, _ in records if retry for r in retry.results),
            'retry_answers': sum(len(retry.results) for _, retry, _ in records if retry),
        })
        question_answers = defaultdict(Counter)
        for attempt, _, _ in records:
            chapter['students'].add(attempt.student_id)
            chapter['answers'] += len(attempt.results)
            for index, result in enumerate(attempt.results):
                if not result['is_correct']:
                    chapter['wrong'] += 1
                    chapter['students_with_misses'].add(attempt.student_id)
                    question_answers[index][result['options'][result['chosen_index']]] += 1
        for index, counts in question_answers.items():
            question = checkpoint.questions[index]
            mistakes.append({
                'checkpoint_id': checkpoint.id, 'question_index': index, 'assignment': checkpoint.title,
                'chapter': checkpoint.concept, 'question': question['prompt'], 'source': question['source'],
                'expected': question['options'][question['correct_index']], 'students_answered': len(records),
                'wrong_count': counts.total(),
                'wrong_choices': [{'answer': answer, 'count': count} for answer, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))],
            })
        if checkpoint.written_prompt:
            scores = [job.result_json['score_percent'] for _, _, job in records if job and job.status == 'completed' and job.result_json]
            estimates.append({
                'id': checkpoint.id, 'title': checkpoint.title, 'responses': sum(bool(a.written_response) for a, _, _ in records),
                'estimated': len(scores), 'average_percent': round(sum(scores) / len(scores), 1) if scores else None,
            })

    chapter_rows = []
    for chapter in chapters.values():
        wrong_rate = percent(chapter['wrong'], chapter['answers'])
        chapter_rows.append({
            **chapter, 'students': len(chapter['students']), 'students_with_misses': len(chapter['students_with_misses']),
            'wrong_percent': wrong_rate,
            'reteach': len(chapter['students_with_misses']) >= 2 and wrong_rate is not None and wrong_rate >= 30,
        })
    chapter_rows.sort(key=lambda row: (not row['reteach'], -(row['wrong_percent'] or 0), row['chapter'].casefold()))
    mistakes.sort(key=lambda row: (-row['wrong_count'], -row['wrong_count'] / row['students_answered'], row['checkpoint_id'], row['question_index']))
    assignments.sort(key=lambda row: (row['due_at'] is None, row['due_at'], row['title'].casefold()))
    return {'students': len(active), 'assignments': assignments, 'chapters': chapter_rows, 'mistakes': mistakes, 'written_estimates': estimates}


@router.get('/companies/{org_id}/report')
def centre_report(org_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    member(db, org_id, user, owner=True)
    sections = db.query(models.ClassSection).join(models.Course).filter(
        models.Course.organization_id == org_id, models.ClassSection.status == 'active'
    ).order_by(models.ClassSection.name).all()
    people, classes = set(), []
    for section in sections:
        people.update(e.student_id for e in section.enrollments if e.status == 'active')
        report = section_report(db, section)
        classes.append(dict(
            id=section.id, name=section.name, title=section.course.title, teacher=_display_name(section.instructor),
            completed=sum(a['completed'] for a in report['assignments']),
            expected=sum(a['students'] for a in report['assignments']),
            answers=sum(c['answers'] for c in report['chapters']),
            wrong=sum(c['wrong'] for c in report['chapters']),
            **report,
        ))
    totals = {key: sum(row[key] for row in classes) for key in ('completed', 'expected', 'answers', 'wrong')}
    return dict(students=len(people), classes=classes, **totals)


@router.get('/student/evidence')
def student_evidence(user=Depends(require_account_role('student')), db: Session = Depends(get_db)):
    """Only the requesting student's active class work. No draft content or answer keys."""
    from .helpers import _active_section_ids
    from services.study import iso
    ids = _active_section_ids(db, user)
    names = {s.id: s.name for s in db.query(models.ClassSection).filter(models.ClassSection.id.in_(ids))}
    events, weak = [], []
    answers = correct = recovered = 0
    for row, progress in db.query(models.ClassStudy, models.ClassStudyProgress).join(
        models.ClassStudyProgress, models.ClassStudyProgress.study_id == models.ClassStudy.id
    ).filter(models.ClassStudy.section_id.in_(ids), models.ClassStudy.status == 'published',
             models.ClassStudyProgress.student_id == user.id, models.ClassStudyProgress.completed_at.is_not(None)):
        events.append(dict(id=f'study-{row.id}', title=row.title, timestamp=iso(progress.completed_at),
                           content=f'{names[row.section_id]} · Completed {row.kind}',
                           url=f'/student/learning?section={row.section_id}&view=Study&item={row.id}'))
    for check, attempt, retry in db.query(models.LearningCheckpoint, models.CheckpointAttempt, models.CheckpointRetry).join(
        models.CheckpointAttempt, models.CheckpointAttempt.checkpoint_id == models.LearningCheckpoint.id
    ).outerjoin(models.CheckpointRetry, models.CheckpointRetry.attempt_id == models.CheckpointAttempt.id).filter(
        models.LearningCheckpoint.section_id.in_(ids), models.LearningCheckpoint.status == 'published',
        models.CheckpointAttempt.student_id == user.id):
        url = f'/student/learning?section={check.section_id}&view=Checkpoints&item={check.id}'
        count = len(attempt.results)
        right = sum(r['is_correct'] for r in attempt.results)
        answers += count
        correct += right
        fixed = sum(r['is_correct'] for r in retry.results) if retry else 0
        recovered += fixed
        label = names[check.section_id]
        events.append(dict(id=f'quiz-{check.id}', title=check.title, timestamp=iso(attempt.submitted_at),
                           content=f'{label} · {right} of {count} correct on first attempt', url=url))
        if retry:
            events.append(dict(id=f'retry-{check.id}', title=check.title, timestamp=iso(retry.submitted_at),
                               content=f'{label} · {fixed} of {count - right} corrected on retry', url=url))
        if count > right + fixed:
            weak.append(dict(chapter=check.concept, title=check.title, subject=label, missed=count-right-fixed,
                             total=count, retried=bool(retry), url=url))
    return dict(answers=answers, correct=correct, recovered=recovered,
                events=sorted(events, key=lambda event: event['timestamp'], reverse=True),
                weak=sorted(weak, key=lambda row: -row['missed']))
