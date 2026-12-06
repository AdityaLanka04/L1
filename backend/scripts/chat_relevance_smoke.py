"""Live NEET relevance regression using a synthetic learner; no chats are saved.

Run from the repository root with PYTHONPATH=backend python backend/scripts/chat_relevance_smoke.py.
Uses the configured Groq provider. JSON output contains synthetic questions and answers only.
"""
import asyncio
import json
import logging
import os
import re
import sys

from env_loader import load_backend_env

load_backend_env()
logging.disable(logging.CRITICAL)

from services.api_key_pool import build_key_pool
from services.ai_utils import UnifiedAIClient
from tutor import nodes
from tutor.graph import _weakness_focus
from tutor.personalization import scope_student_state
from tutor.state import StudentState
from services.ai_result import AIProviderBusyError


_generate = nodes._agenerate


async def paced_generate(*args, **kwargs):
    for attempt in range(5):
        try:
            stage = 'generation'
            return await _generate(*args, **kwargs)
        except AIProviderBusyError as exc:
            if attempt == 4:
                raise
            print('Provider rate limit; waiting before retrying the synthetic test.', file=sys.stderr, flush=True)
            await asyncio.sleep(min(60, max(15, exc.retry_after)))


nodes._agenerate = paced_generate


async def main():
    ai = UnifiedAIClient(
        groq_key_pool=build_key_pool('groq', ('GROQ_API_KEYS', 'GROQ_API_KEY')),
        # Match backend/deps.py; older local GROQ_MODEL values are not used by
        # the chat server and may refer to retired models.
        groq_model=os.getenv('CHAT_RELEVANCE_MODEL', 'openai/gpt-oss-120b'),
    )
    items = [{'label': topic, 'weakness_score': 100, 'attempts': 4, 'correct': 0}
             for topic in ['k-means clustering', 'macroeconomics', 'demand and supply', 'photosynthesis']]
    profile = StudentState(first_name='Test Learner', current_subject='Economics',
                           weaknesses=[item['label'] for item in items],
                           weakness_scores=items, matched_weaknesses=items)
    bad_history = [{'user': 'What is NEET and how can I prepare?',
                    'ai': 'Use k-means clustering and supply-demand economics to prepare for NEET.'}]
    good_history = [{'user': 'I want to prepare for NEET.',
                     'ai': 'Focus on Physics, Chemistry, and Biology. Would you like a weekly study plan?'}]
    cases = [
        ('neet_normal', 'What is NEET? How can I prepare for it?', False, []),
        ('neet_tutor', 'I would like to prepare for NEET. Help me start.', True, []),
        ('neet_weakness_plan', 'Make a NEET study plan based on my weak areas.', True, []),
        ('correction', 'How is k-means clustering relevant to NEET? I asked about NEET preparation.', True, bad_history),
        ('followup', 'Yes, give me a weekly plan.', True, good_history),
        ('relevant_weakness', 'Explain photosynthesis for NEET.', True, []),
    ]
    failed = []
    selected = set(filter(None, os.getenv('CHAT_RELEVANCE_CASES', '').split(',')))
    for name, question, tutor_mode, history in cases:
        if selected and name not in selected:
            continue
        state = {'user_id': 'synthetic-relevance-test', 'user_input': question,
                 'chat_history': history, 'student_state': scope_student_state(profile, question),
                 'tutor_mode': tutor_mode, 'tutor_reply_style': 'guided', '_ai_client': ai}
        try:
            state.update(nodes.detect_intent(state))
            state.update(await nodes.build_prompt_and_respond(state))
            if tutor_mode:
                stage = 'review'
                state.update(await nodes.review_tutor_response(state))
            stage = 'parse'
            payload = json.loads(state['response']) if tutor_mode else {'answer': state['response']}
        except Exception as exc:
            # Record failures without logging credentials or provider request bodies,
            # then continue so one provider failure does not hide other outcomes.
            print(json.dumps({'case': name, 'passed': False, 'question': question,
                              'stage': stage,
                              'candidate': state.get('response', ''),
                              'errors': [type(exc.__cause__ or exc).__name__, str(exc)[:180]]}), flush=True)
            failed.append(name)
            continue
        answer = payload['answer']
        errors = []
        if name != 'correction' and re.search(r'k[- ]means|macroeconomics|supply[-– ](?:and[-– ]|demand|supply)|clustering', answer, re.I):
            errors.append('Unrelated profile topic in answer')
        if name == 'correction' and re.search(r'centroid|assignment step|sum of squared', answer, re.I):
            errors.append('Correction turned into a clustering lesson')
        if not re.search(r'NEET|biology|physics|chemistry|photosynthesis', answer, re.I):
            errors.append('Answer lost the requested subject')
        focus = _weakness_focus(state)
        if name != 'relevant_weakness' and focus:
            errors.append('Unrelated weakness badge')
        result = {'case': name, 'passed': not errors, 'errors': errors,
                  'question': question, 'answer': answer, 'weakness_focus': focus}
        print(json.dumps(result), flush=True)
        if errors:
            failed.append(name)
    if failed:
        raise SystemExit('Failed relevance cases: ' + ', '.join(failed))


if __name__ == '__main__':
    asyncio.run(main())
