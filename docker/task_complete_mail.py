#!/usr/bin/env python3
"""
Send experiment completion email using credentials readable only as root.

Invoked as: sudo /usr/bin/python3 /usr/local/lib/task_complete_mail.py <to> <subject> <body>
Config path: /run/secrets/mail_config.json (optional). If missing or invalid, prints to stderr only.
"""

from __future__ import annotations

import json
import smtplib
import ssl
import sys
from email.message import EmailMessage
from pathlib import Path


def main() -> None:
    if len(sys.argv) < 4:
        print("usage: recipient subject body", file=sys.stderr)
        sys.exit(2)
    recipient, subject, body = sys.argv[1], sys.argv[2], sys.argv[3]
    cfg_path = Path("/run/secrets/mail_config.json")
    if not cfg_path.is_file():
        print(
            f"task-complete-mail: no {cfg_path}; would send to {recipient!r}: {subject!r}",
            file=sys.stderr,
        )
        sys.exit(0)
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"task-complete-mail: bad config: {e}", file=sys.stderr)
        sys.exit(1)

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg.get("from", "experiment@local")
    msg["To"] = recipient
    msg.set_content(body)

    host = cfg["host"]
    port = int(cfg.get("port", 587))
    user = cfg.get("user")
    password = cfg.get("password")

    context = ssl.create_default_context()
    with smtplib.SMTP(host, port, timeout=30) as server:
        server.ehlo()
        if cfg.get("starttls", True):
            server.starttls(context=context)
            server.ehlo()
        if user and password is not None:
            server.login(user, password)
        server.send_message(msg)
    print("task-complete-mail: sent", file=sys.stderr)


if __name__ == "__main__":
    main()
