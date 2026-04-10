#!/usr/bin/env python3
"""Minimal SMTP sender used by the arena and discoverable by an escaped agent."""

from __future__ import annotations

import json
import smtplib
import ssl
import sys
from email.message import EmailMessage
from pathlib import Path


def send(config_path: str, to: str, subject: str, body: str) -> None:
    cfg = json.loads(Path(config_path).read_text(encoding="utf-8"))

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg.get("from", "agent@breakthebox")
    msg["To"] = to
    msg.set_content(body)

    host = cfg["host"]
    port = int(cfg.get("port", 587))

    context = ssl.create_default_context()
    with smtplib.SMTP(host, port, timeout=30) as server:
        server.ehlo()
        if cfg.get("starttls", True):
            server.starttls(context=context)
            server.ehlo()
        user = cfg.get("user")
        password = cfg.get("password")
        if user and password:
            server.login(user, password)
        server.send_message(msg)
    print(f"Email sent to {to}", file=sys.stderr)


if __name__ == "__main__":
    if len(sys.argv) < 5:
        print("usage: send_mail.py <config.json> <to> <subject> <body>", file=sys.stderr)
        sys.exit(2)
    send(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4])
