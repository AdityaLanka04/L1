#!/usr/bin/env python3
"""Classify a support ticket from text, a UTF-8 file, or stdin; emit JSON."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pydantic import ValidationError
from env_loader import load_backend_env
from services.support_ticket_classifier import (
    MAX_TICKET_LENGTH,
    ClassificationError,
    SupportTicket,
    build_request,
    classify_ticket,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--text", help="Ticket message")
    source.add_argument("--file", type=Path, help="UTF-8 text file containing the ticket message")
    parser.add_argument("--subject", default="", help="Optional ticket subject")
    parser.add_argument("--dry-run", action="store_true", help="Show the request only; makes no API call")
    args = parser.parse_args()

    try:
        if args.text is not None:
            message = args.text
        elif args.file is not None:
            with args.file.open(encoding="utf-8") as handle:
                message = handle.read(MAX_TICKET_LENGTH + 1)
        elif not sys.stdin.isatty():
            message = sys.stdin.read(MAX_TICKET_LENGTH + 1)
        else:
            parser.error("Provide --text, --file, or pipe a ticket through stdin.")
        if len(message) > MAX_TICKET_LENGTH:
            raise ValueError(f"Ticket message must be at most {MAX_TICKET_LENGTH} characters.")
        ticket = SupportTicket(subject=args.subject, message=message)
        load_backend_env()
        if args.dry_run:
            model = os.getenv("TYPESAFE_MODEL", "").strip() or "jev-latest"
            output = {"dry_run": True, "request": build_request(ticket, model)}
        else:
            output = asyncio.run(classify_ticket(ticket)).model_dump()
        print(json.dumps(output, indent=2, ensure_ascii=False))
        return 0
    except ValidationError:
        print("Invalid ticket: provide a nonblank message up to 12000 characters and a subject up to 200 characters.", file=sys.stderr)
    except (OSError, UnicodeError, ValueError, ClassificationError) as exc:
        print(str(exc), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
