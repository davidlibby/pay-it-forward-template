"""Create the Pay It Forward tables in an (empty) Airtable base. Safe to re-run.

    uv run python scripts/setup_airtable.py --dry-run
    uv run python scripts/setup_airtable.py

Needs AIRTABLE_TOKEN (with schema.bases:write) and AIRTABLE_BASE_ID in .env.
Only adds tables and fields that are missing; never deletes or renames anything.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import typer
from pyairtable import Api

from pif.config import env
from pif.effects import Effects
from pif.log import RunLog
from pif.store.schema import CREATE_ORDER, TABLES


def _spec(name: str, spec: dict, table_ids: dict[str, str]) -> dict:
    s = {"name": name, "type": spec["type"]}
    if spec["type"] == "multipleRecordLinks":
        s["options"] = {"linkedTableId": table_ids[spec["link_to"]]}
    elif "options" in spec:
        s["options"] = spec["options"]
    return s


def main(dry_run: bool = typer.Option(False, "--dry-run", help="Print what would be created")):
    log = RunLog("setup", dry_run)
    fx = Effects(dry_run, log)
    base = Api(env("AIRTABLE_TOKEN")).base(env("AIRTABLE_BASE_ID"))
    existing = {t.name: t for t in base.schema().tables}
    table_ids = {name: t.id for name, t in existing.items()}

    for tname in CREATE_ORDER:
        cols = TABLES[tname]
        if tname not in existing:
            # Create with all non-link fields first; links need the other table's id.
            if any(s["type"] == "multipleRecordLinks" and s["link_to"] not in table_ids for _, _, s in cols):
                log.say(f"[dry-run] {tname} links to a table that doesn't exist yet; it would be linked on a live run.")
            fields = [
                _spec(n, s, table_ids) for _, n, s in cols
                if s["type"] != "multipleRecordLinks" or s["link_to"] in table_ids
            ]
            res = fx.write(f"create table {tname} with {len(fields)} fields",
                           base.create_table, tname, fields)
            table_ids[tname] = res.id if hasattr(res, "id") else res["id"]
            continue
        have = {f.name for f in existing[tname].fields}
        table = base.table(existing[tname].id)  # the Meta API needs the table id here, not its name
        for _, n, s in cols:
            if n in have:
                continue
            spec = _spec(n, s, table_ids)
            fx.write(f"add field '{n}' to {tname}", table.create_field,
                     spec["name"], spec["type"], options=spec.get("options"))
    log.say("Airtable setup finished." if not dry_run else "Dry run finished; nothing was changed.")


if __name__ == "__main__":
    typer.run(main)
