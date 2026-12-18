"""In-memory store for tests and --offline runs."""

from __future__ import annotations

from uuid import uuid4

from pif.effects import Effects
from pif.models import Commitment, Contact, Share
from pif.store.base import Store


class MemoryStore(Store):
    def __init__(self, effects: Effects, contacts=None, commitments=None, shares=None):
        super().__init__(effects)
        self.contacts: list[Contact] = list(contacts or [])
        self.commitments: list[Commitment] = list(commitments or [])
        self.shares: list[Share] = list(shares or [])
        self.runs: list[dict] = []
        self.write_calls = 0  # tests assert this stays 0 in dry-run

    def list_contacts(self) -> list[Contact]:
        return list(self.contacts)

    def list_commitments(self, contact_id=None) -> list[Commitment]:
        return [c for c in self.commitments if contact_id in (None, c.contact_id)]

    def list_shares(self, contact_id=None) -> list[Share]:
        return [s for s in self.shares if contact_id in (None, s.contact_id)]

    def _new_id(self) -> str:
        self.write_calls += 1
        return "rec" + uuid4().hex[:14]

    def _create_contact(self, contact: Contact) -> dict:
        c = contact.model_copy(update={"id": self._new_id()})
        self.contacts.append(c)
        return {"id": c.id}

    def _create_commitment(self, c: Commitment) -> dict:
        new = c.model_copy(update={"id": self._new_id()})
        self.commitments.append(new)
        return {"id": new.id}

    def _create_run(self, run: dict) -> dict:
        rid = self._new_id()
        self.runs.append({**run, "id": rid})
        return {"id": rid}

    def _create_share(self, share: Share) -> dict:
        new = share.model_copy(update={"id": self._new_id()})
        self.shares.append(new)
        return {"id": new.id}

    def _update_contact(self, contact_id: str, fields: dict) -> dict:
        self.write_calls += 1
        for i, c in enumerate(self.contacts):
            if c.id == contact_id:
                self.contacts[i] = c.model_copy(update=fields)
        return {"id": contact_id}

    def _update_share(self, share_id: str, fields: dict) -> dict:
        self.write_calls += 1
        for i, s in enumerate(self.shares):
            if s.id == share_id:
                self.shares[i] = s.model_copy(update=fields)
        return {"id": share_id}
