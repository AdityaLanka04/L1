# Support-ticket classifier

The classifier sends a ticket to TypeSafe's System One API and asks three independent questions in one request. It is available as a Python service, authenticated FastAPI endpoint, and CLI. It returns suggestions; it does not save tickets, contact customers, or assign work.

## Setup

Use Python 3.10+ and the backend's installed dependencies. The integration uses `httpx` directly with the documented HTTP API; no TypeSafe SDK is required.

Create a key at [TypeSafe Console](https://console.typesafe.ai/) and set the following in the backend environment or the project's untracked `.env`:

```dotenv
TYPESAFE_API_KEY=your-key
TYPESAFE_MODEL=jev-latest
```

Keep the key server-side. `TYPESAFE_MODEL` is optional and defaults to `jev-latest`; pin a supported version when evaluating repeatability. Installing the skill does not provision API access.

For a small standalone CLI environment, from the repository root:

```sh
python3.12 -m venv .local/support-classifier-venv
.local/support-classifier-venv/bin/python -m pip install 'httpx>=0.27,<1' 'pydantic==2.13.4' 'python-dotenv>=1,<2'
```

## Classify from the terminal

From the repository root, using the backend environment's Python:

```sh
python backend/scripts/classify_support_ticket.py \
  --subject 'Service unavailable' \
  --text 'Every API request returns 500 and all customer orders are blocked. Thanks for investigating.'
```

The script also accepts `--file ticket.txt` or piped UTF-8 text. It writes the result as JSON to stdout and returns a nonzero exit code with an error on stderr when classification fails. The subject is limited to 200 characters and the message to 12,000 characters.

To inspect the request before configuring a key, add `--dry-run`. This returns `dry_run: true` and the outgoing request; it does not return a classification or call TypeSafe.

## API

Restart the existing backend after configuring the key. The endpoint is included in its `/docs` page:

```http
POST /api/support/classify
Authorization: Bearer <your-existing-app-access-token>
Content-Type: application/json

{
  "subject": "Service unavailable",
  "message": "Every API request returns 500 and all customer orders are blocked. Thanks for investigating."
}
```

The API uses the app's existing user authentication and `ai_light` rate-limit tier. The CLI calls TypeSafe directly and does not use app authentication or app rate limits.

Illustrative response, not a recorded model result:

```json
{
  "department": {
    "label": "technical",
    "confidence": 0.9,
    "probabilities": {"billing": 0.02, "technical": 0.94, "sales": 0.02, "general": 0.02}
  },
  "urgency": {"label": "urgent", "probability": 0.95},
  "frustration": {
    "label": "calm",
    "score": 0.1,
    "confidence": 0.9,
    "probabilities": {"0": 0.9, "1": 0.1, "2": 0.0}
  },
  "needs_review": false,
  "review_reasons": [],
  "model": "jev-example",
  "usage": {"input_tokens": 400, "output_tokens": 50}
}
```

## How to interpret results

| Field | Meaning |
| --- | --- |
| Department | `billing`, `technical`, `sales`, or `general` (including unclear/no-match requests), selected with a Choice question. |
| Urgency | A Noul probability that prompt attention is required: `urgent` at ≥0.8, `routine` at ≤0.2, otherwise `uncertain`. A probability near 0.5 represents uncertainty, not medium urgency. |
| Frustration | A Score from 0 (calm) through 1 (frustrated) to 2 (very frustrated). The label uses the most probable level; low confidence produces `uncertain`. |
| Review | Recommended for general triage, department/frustration confidence below 0.65, or uncertain urgency. The underlying probabilities remain available. |

Questions, department definitions, and thresholds are centralized in `backend/services/support_ticket_classifier.py`. These are initial defaults, not thresholds calibrated on your customers. Confidence describes how concentrated the model's answer distribution is; it does not guarantee correctness. Evaluate real labeled examples before using the suggestions for automatic routing. In particular, a calm customer can have an urgent outage and an angry customer can have a routine billing question.

Missing/rejected credentials and temporary provider failures return 503; timeouts return 504; malformed or other failed provider responses return 502. Invalid client input returns 422. No provider body or key is included in errors, and no classification is fabricated after a failure. Calls use a 5-second connection timeout and 20-second read/write/pool timeouts. Failed calls are not retried automatically; callers can retry transient failures with backoff.

## Verification

The offline suite uses a simulated HTTP provider and the real FastAPI route/auth dependency to test payloads, uncertainty, schema validation, provider failures, and CLI behavior:

```sh
python -m pytest backend/tests/test_support_ticket_classifier.py -q
```

With a configured key, opt in to six live checks using synthetic English/Spanish tickets, different emotional tones, a general request, and an adversarial instruction embedded in a ticket:

```sh
TYPESAFE_RUN_LIVE_TESTS=1 python -m pytest backend/tests/test_support_ticket_classifier_live.py -q
```

The live checks require `TYPESAFE_API_KEY` in the process environment and are skipped by default. They incur API usage and are a small smoke evaluation, not an accuracy benchmark. Offline tests cannot establish model accuracy.

References: [HTTP API](https://docs.typesafe.ai/api), [Choice](https://docs.typesafe.ai/primitives/choice), [Noul](https://docs.typesafe.ai/primitives/noul), [Score](https://docs.typesafe.ai/primitives/score), [confidence cookbook](https://docs.typesafe.ai/cookbooks/classification_using_confidence).
