"""Generate a 50-thread synthetic evaluation dataset for Support Desk."""

import json
from pathlib import Path

TEMPLATES = [
    ("Bug", "high", "Export PDF returns 500 error", "When I click Export on the monthly report, the page crashes with a 500 error. We need this fixed for our board meeting."),
    ("Bug", "urgent", "Production API returning 502 Bad Gateway", "Our entire integration is down since 9 AM UTC with 502 errors on every POST request. Please escalate immediately."),
    ("Bug", "medium", "Dashboard chart tooltip overlaps legend", "On Firefox, hovering over the weekly chart makes the tooltip cover the legend text. Not blocking, but hard to read."),
    ("Billing", "high", "Charged twice on monthly invoice", "We noticed two identical charges of $499 on our corporate card for October. Please review our billing statement."),
    ("Billing", "medium", "Need updated VAT number on invoice", "Could you update our billing profile with our new EU VAT ID and reissue last month's invoice PDF?"),
    ("Billing", "low", "Question about annual plan discount", "We are considering switching from monthly to annual billing next quarter. What discount applies for 25 seats?"),
    ("Access", "high", "SSO login redirects to 404 page", "After our Okta certificate rotation, none of our team members can sign in via SSO. Everyone is locked out."),
    ("Access", "medium", "Add new developer to workspace", "Please grant member access for maya@acme.com so she can view assigned project tickets."),
    ("Access", "urgent", "Admin account locked out after MFA reset", "Our primary admin lost their phone and cannot pass MFA. We urgently need an account recovery reset."),
    ("Feature Request", "low", "Support dark mode in ticket portal", "It would be great to have a dark mode toggle in the Support Desk UI for late-night on-call shifts."),
    ("Feature Request", "low", "Export audit trail as CSV", "Can you add a CSV export button on the Audit Trail tab for quarterly compliance reviews?"),
    ("Question", "medium", "How long are email attachments retained?", "Our compliance team is asking about retention policies for uploaded PDF and log attachments."),
    ("Question", "low", "Where do we configure IMAP polling interval?", "Is the 60-second polling interval configurable via environment variables or the Settings screen?"),
]

SENDERS = [
    ("alice@acme.com", "Acme Corp"),
    ("bob@globex.com", "Globex"),
    ("carol@acme.com", "Acme Corp"),
    ("dave@globex.com", "Globex"),
]


def main() -> None:
    threads = []
    for idx in range(1, 51):
        cat, prio, base_subj, base_body = TEMPLATES[(idx - 1) % len(TEMPLATES)]
        sender, _ = SENDERS[(idx - 1) % len(SENDERS)]
        root_mid = f"<eval-{idx}-1@test.local>"
        reply_mid = f"<eval-{idx}-2@test.local>"

        messages = [
            {
                "sender": sender,
                "subject": f"[#{idx}] {base_subj}",
                "body": base_body,
                "message_id": root_mid,
                "in_reply_to": None,
                "references": None,
            }
        ]
        # Alternate between In-Reply-To, References, and Re: subject fallback
        mode = idx % 3
        if mode == 0:
            messages.append(
                {
                    "sender": sender,
                    "subject": f"Re: [#{idx}] {base_subj}",
                    "body": "Just following up—let us know if you need any extra logs or screenshots from our side.",
                    "message_id": reply_mid,
                    "in_reply_to": root_mid,
                    "references": None,
                }
            )
        elif mode == 1:
            messages.append(
                {
                    "sender": sender,
                    "subject": f"Re: [#{idx}] {base_subj}",
                    "body": "Adding another detail: this started happening right after yesterday's deployment.",
                    "message_id": reply_mid,
                    "in_reply_to": None,
                    "references": f"<unrelated@test.local> {root_mid}",
                }
            )
        else:
            messages.append(
                {
                    "sender": sender,
                    "subject": f"Re: [#{idx}] {base_subj}",
                    "body": "Quick update: we tried clearing browser cache and the same behavior persists.",
                    "message_id": reply_mid,
                    "in_reply_to": None,
                    "references": None,
                }
            )

        threads.append(
            {
                "thread_id": idx,
                "expected_category": cat,
                "expected_priority": prio,
                "messages": messages,
            }
        )

    out_path = Path(__file__).parent / "test_threads_50.json"
    out_path.write_text(json.dumps(threads, indent=2), encoding="utf-8")
    print(f"Wrote {len(threads)} threads to {out_path}")


if __name__ == "__main__":
    main()
