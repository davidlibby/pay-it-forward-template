"""Airtable-backed store (source of truth)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pyairtable import Api

from pif.config import env
from pif.effects import Effects
from pif.models import Commitment, Contact, Share
from pif.store.base import Store
from pif.store.schema import TABLES, field_map

LINE_LISTS = {"topics", "light_personal"}  # stored one-per-line in a long text field
LINKS = {"contact_id"}


def _to_fields(table: str, data: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    fmap = field_map(table)
    for attr, value in data.items():
        if attr not in fmap or value is None or attr == "id":
            continue
        if attr in LINE_LISTS:
            value = "\n".join(value)
        elif attr in LINKS:
            value = [value]
        elif isinstance(value, (date, datetime)):
            value = value.isoformat()
        out[fmap[attr]] = value
    return out


def _from_fields(table: str, record: dict) -> dict[str, Any]:
    rev = {name: attr for attr, name, _ in TABLES[table]}
    data: dict[str, Any] = {"id": record["id"]}
    for name, value in record.get("fields", {}).items():
        attr = rev.get(name)
        if not attr:
            continue  # columns you add by hand in Airtable are ignored, not lost
        if attr in LINE_LISTS:
            value = [v.strip() for v in str(value).splitlines() if v.strip()]
        elif attr in LINKS:
            value = value[0] if value else None
        data[attr] = value
    return data


class AirtableStore(Store):
    def __init__(self, effects: Effects):
        super().__init__(effects)
        self.api = Api(env("AIRTABLE_TOKEN"))
        self.base_id = env("AIRTABLE_BASE_ID")

    def _t(self, name: str):
        return self.api.table(self.base_id, name)

    def list_contacts(self) -> list[Contact]:
        return [Contact.model_validate(_from_fields("Contacts", r)) for r in self._t("Contacts").all()]

    def list_commitments(self, contact_id=None) -> list[Commitment]:
        rows = [Commitment.model_validate(_from_fields("Commitments", r)) for r in self._t("Commitments").all()]
        return [c for c in rows if contact_id in (None, c.contact_id)]

    def list_shares(self, contact_id=None) -> list[Share]:
        rows = [Share.model_validate(_from_fields("Shares", r)) for r in self._t("Shares").all()]
        return [s for s in rows if contact_id in (None, s.contact_id)]

    def _create_contact(self, contact: Contact) -> dict:
        return self._t("Contacts").create(_to_fields("Contacts", contact.model_dump()), typecast=True)

    def _create_commitment(self, c: Commitment) -> dict:
        return self._t("Commitments").create(_to_fields("Commitments", c.model_dump()), typecast=True)

    def _create_run(self, run: dict) -> dict:
        return self._t("Runs").create(_to_fields("Runs", run), typecast=True)

    def _create_share(self, share: Share) -> dict:
        return self._t("Shares").create(_to_fields("Shares", share.model_dump()), typecast=True)

    def _update_contact(self, contact_id: str, fields: dict) -> dict:
        return self._t("Contacts").update(contact_id, _to_fields("Contacts", fields), typecast=True)

    def _update_share(self, share_id: str, fields: dict) -> dict:
        return self._t("Shares").update(share_id, _to_fields("Shares", fields), typecast=True)
