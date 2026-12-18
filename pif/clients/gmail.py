"""Gmail: drafts and reading only. NOTHING IS EVER SENT.

Google has no OAuth scope that allows creating drafts but forbids sending
(`gmail.compose` can do both), so the guarantee lives here, in code:

`_Guard` wraps the Google API client and lets through only the exact call
paths in ALLOWED. Anything else (messages.send, drafts.send, messages.insert,
messages.import, drafts.update, deletes, settings, filters, forwarding...)
raises NeverSendError before any request is built. Tests check this.
"""

from __future__ import annotations

import base64
from email.message import EmailMessage

ALLOWED: set[tuple[str, ...]] = {
    ("users", "getProfile"),
    ("users", "drafts", "create"),
    ("users", "drafts", "get"),
    ("users", "drafts", "list"),
    ("users", "messages", "get"),
    ("users", "messages", "list"),
    ("users", "threads", "get"),
}
_PREFIXES = {p[:i] for p in ALLOWED for i in range(1, len(p))}


class NeverSendError(PermissionError):
    pass


class _Guard:
    def __init__(self, target, path: tuple[str, ...] = ()):
        self._target = target
        self._path = path

    def __getattr__(self, name: str):
        path = self._path + (name,)
        if path not in ALLOWED and path not in _PREFIXES:
            raise NeverSendError(
                f"Blocked Gmail API call {'.'.join(path)}: this system only creates drafts and reads mail."
            )
        attr = getattr(self._target, name)

        def call(*args, **kwargs):
            result = attr(*args, **kwargs)
            return result if path in ALLOWED else _Guard(result, path)

        return call


def build_message(to: str, subject: str, body: str) -> dict:
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)  # plain text only
    return {"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode()}


def draft_link(message_id: str) -> str:
    return f"https://mail.google.com/mail/u/0/#drafts?compose={message_id}"


class Gmail:
    """The only Gmail object the rest of the code ever sees."""

    def __init__(self, service=None):
        if service is None:
            from googleapiclient.discovery import build

            from pif.clients.google_auth import credentials
            service = build("gmail", "v1", credentials=credentials(), cache_discovery=False)
        self._svc = _Guard(service)

    def profile_email(self) -> str:
        return self._svc.users().getProfile(userId="me").execute()["emailAddress"]

    def create_draft(self, to: str, subject: str, body: str) -> dict:
        """Returns {'id': draft_id, 'message': {'id': ..., 'threadId': ...}}."""
        return self._svc.users().drafts().create(
            userId="me", body={"message": build_message(to, subject, body)}
        ).execute()

    def get_draft(self, draft_id: str) -> dict | None:
        from googleapiclient.errors import HttpError
        try:
            return self._svc.users().drafts().get(userId="me", id=draft_id, format="full").execute()
        except HttpError as e:
            if e.resp.status == 404:
                return None  # sent or deleted
            raise

    def search(self, query: str, max_results: int = 20) -> list[dict]:
        res = self._svc.users().messages().list(userId="me", q=query, maxResults=max_results).execute()
        return res.get("messages", [])

    def get_message(self, message_id: str) -> dict:
        return self._svc.users().messages().get(userId="me", id=message_id, format="full").execute()

    def get_thread(self, thread_id: str) -> dict:
        return self._svc.users().threads().get(userId="me", id=thread_id, format="metadata").execute()
