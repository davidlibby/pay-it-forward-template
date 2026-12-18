"""Storage interface. Airtable in production, in-memory in tests.

All writes go through Effects, so dry-run never touches storage.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from pif.effects import Effects
from pif.models import Commitment, Contact, Share


class Store(ABC):
    def __init__(self, effects: Effects):
        self.effects = effects

    # ----- reads -----
    @abstractmethod
    def list_contacts(self) -> list[Contact]: ...

    @abstractmethod
    def list_commitments(self, contact_id: str | None = None) -> list[Commitment]: ...

    @abstractmethod
    def list_shares(self, contact_id: str | None = None) -> list[Share]: ...

    def find_contact(self, email: str | None, name: str, company: str | None) -> Contact | None:
        for c in self.list_contacts():
            if email and c.email and c.email.lower() == email.lower():
                return c
            if (
                c.name.strip().lower() == name.strip().lower()
                and (c.company or "").strip().lower() == (company or "").strip().lower()
            ):
                return c
        return None

    # ----- writes (each goes through self.effects.write) -----
    def create_contact(self, contact: Contact) -> str:
        res = self.effects.write(
            f"create contact '{contact.name}' ({contact.company or 'no company'}) in Airtable",
            self._create_contact, contact,
        )
        return res["id"]

    def create_commitment(self, c: Commitment) -> str:
        res = self.effects.write(
            f"create commitment [{c.owner}] '{c.description}' due {c.due or 'n/a'}",
            self._create_commitment, c,
        )
        return res["id"]

    def create_share(self, share: Share) -> str:
        res = self.effects.write(
            f"log share '{share.title}' ({share.kind}) for contact {share.contact_id} in Shares",
            self._create_share, share,
        )
        return res["id"]

    def update_contact(self, contact_id: str, fields: dict, label: str = "") -> None:
        self.effects.write(f"update contact {label or contact_id}: {fields}", self._update_contact, contact_id, fields)

    def update_share(self, share_id: str, fields: dict, label: str = "") -> None:
        self.effects.write(f"update share {label or share_id}: {fields}", self._update_share, share_id, fields)

    def create_run(self, run: dict) -> str:
        res = self.effects.write(f"record run {run.get('run_id')} in Runs", self._create_run, run)
        return res["id"]

    @abstractmethod
    def _create_contact(self, contact: Contact) -> dict: ...

    @abstractmethod
    def _create_commitment(self, c: Commitment) -> dict: ...

    @abstractmethod
    def _create_run(self, run: dict) -> dict: ...

    @abstractmethod
    def _create_share(self, share: Share) -> dict: ...

    @abstractmethod
    def _update_contact(self, contact_id: str, fields: dict) -> dict: ...

    @abstractmethod
    def _update_share(self, share_id: str, fields: dict) -> dict: ...
