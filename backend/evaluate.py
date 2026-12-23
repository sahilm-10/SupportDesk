"""Run end-to-end evaluation metrics on the 50-thread synthetic test set."""

import argparse
import json
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.database import Base
from app.models import AIRun, Client, Ticket, User
from app.services.ai_service import run_reply_draft, run_summary, run_triage
from app.services.threading import DuplicateMessageError, ingest_incoming_email


def evaluate(dataset_path: Path, provider: str, limit: int | None = None) -> dict:
    settings.ai_provider = provider
    threads = json.loads(dataset_path.read_text(encoding="utf-8"))
    if limit:
        threads = threads[:limit]

    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = SessionLocal()

    db.add_all(
        [
            User(name="Jordan (Admin)", email="jordan@supportdesk.local", role="admin", can_reply=True),
            User(name="Alex (Member)", email="alex@supportdesk.local", role="member", can_reply=False),
            Client(name="Acme Corp", email_domain="acme.com"),
            Client(name="Globex", email_domain="globex.com"),
        ]
    )
    db.commit()

    total_messages = 0
    correct_threads = 0
    duplicate_attempts = 0
    duplicate_leaks = 0

    triage_cat_correct = 0
    triage_prio_correct = 0
    thread_words_list: list[int] = []
    summary_words_list: list[int] = []
    drafts_generated = 0

    for item in threads:
        expected_ticket_id: int | None = None
        for idx, msg in enumerate(item["messages"]):
            total_messages += 1
            ticket, _, _ = ingest_incoming_email(
                db,
                sender=msg["sender"],
                subject=msg["subject"],
                body=msg["body"],
                message_id=msg["message_id"],
                in_reply_to=msg["in_reply_to"],
                references=msg["references"],
            )
            if idx == 0:
                expected_ticket_id = ticket.id
                correct_threads += 1
            elif ticket.id == expected_ticket_id:
                correct_threads += 1

            # Test duplicate protection on the first message of each thread
            if idx == 0:
                duplicate_attempts += 1
                try:
                    ingest_incoming_email(
                        db,
                        sender=msg["sender"],
                        subject=msg["subject"],
                        body=msg["body"],
                        message_id=msg["message_id"],
                    )
                    duplicate_leaks += 1
                except DuplicateMessageError:
                    pass

        ticket_obj = db.get(Ticket, expected_ticket_id)
        assert ticket_obj is not None

        tri, _ = run_triage(db, ticket_obj)
        if tri is not None:
            if tri.category == item["expected_category"]:
                triage_cat_correct += 1
            if tri.priority == item["expected_priority"]:
                triage_prio_correct += 1

        sm, _ = run_summary(db, ticket_obj)
        thread_word_count = sum(len(m.body.split()) for m in ticket_obj.messages)
        thread_words_list.append(thread_word_count)
        if sm is not None:
            summary_words_list.append(len(sm.summary.split()))

        dr, _ = run_reply_draft(db, ticket_obj, tone="moderate")
        if dr is not None and dr.draft.strip():
            drafts_generated += 1

    ai_runs = db.scalars(select(AIRun)).all()
    total_cost = sum(r.cost for r in ai_runs)
    total_tokens = sum(r.tokens for r in ai_runs)
    n_threads = len(threads)

    avg_thread_words = sum(thread_words_list) / max(1, len(thread_words_list))
    avg_summary_words = sum(summary_words_list) / max(1, len(summary_words_list))
    compression_pct = (
        max(0.0, (1.0 - (avg_summary_words / avg_thread_words)) * 100.0)
        if avg_thread_words > 0
        else 0.0
    )

    metrics = {
        "provider": provider,
        "threads_evaluated": n_threads,
        "threading_accuracy_pct": round((correct_threads / total_messages) * 100, 2),
        "duplicate_rate_pct": round((duplicate_leaks / duplicate_attempts) * 100, 2),
        "triage_category_accuracy_pct": round((triage_cat_correct / n_threads) * 100, 2),
        "triage_priority_accuracy_pct": round((triage_prio_correct / n_threads) * 100, 2),
        "avg_thread_words": round(avg_thread_words, 1),
        "avg_summary_words": round(avg_summary_words, 1),
        "summary_compression_pct": round(compression_pct, 1),
        "draft_presence_pct": round((drafts_generated / n_threads) * 100, 2),
        "total_tokens": total_tokens,
        "ai_cost_per_ticket_usd": round(total_cost / max(1, n_threads), 6),
    }
    db.close()
    return metrics


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate Support Desk on 50 threads.")
    parser.add_argument(
        "--provider",
        default="ollama",
        choices=["ollama", "mock", "openai"],
        help="AI provider to evaluate (default: ollama)",
    )
    parser.add_argument("--limit", type=int, default=None, help="Optional thread limit")
    args = parser.parse_args()

    dataset = Path(__file__).parent / "eval" / "test_threads_50.json"
    metrics = evaluate(dataset, provider=args.provider, limit=args.limit)
    print("\n=== Support Desk Evaluation Metrics ===")
    for k, v in metrics.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
