"""Offline, reviewed upgrade of v1 video text links. See contract/README.md."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from .domain.mentions import explicit_links, legacy_text_mentions
from .store.base import Db
from .store.graph import GraphMixin


def candidates(db: Db, project: str) -> list[dict]:
    nodes = db.execute(
        "SELECT id, title, kind, prompt FROM nodes WHERE project_id = ? AND deleted_at IS NULL "
        "ORDER BY id",
        (project,),
    ).fetchall()
    kinds = {n["title"]: n["kind"] for n in nodes if n["title"]}
    sources = {n["title"]: n["id"] for n in nodes if n["title"]}
    runs = db.execute(
        "SELECT r.step, r.prompt FROM step_runs r JOIN projects p ON p.id = r.project_id "
        "JOIN collections c ON c.id = p.collection_id "
        "JOIN collection_workflows w ON w.id = c.active_workflow_id "
        "WHERE p.id = ? AND EXISTS (SELECT 1 FROM "
        "jsonb_array_elements(w.definition::jsonb->'steps') AS s "
        "WHERE s->>'key' = r.step AND s->>'kind' = 'video') ORDER BY r.step",
        (project,),
    ).fetchall()
    prompts = [("node", n["id"], n["prompt"]) for n in nodes if n["kind"] == "video"]
    prompts.extend(("step", r["step"], r["prompt"]) for r in runs)
    result = []
    for kind, key, prompt in prompts:
        spans = legacy_text_mentions(prompt, kinds)
        if spans:
            result.append(
                {
                    "kind": kind,
                    "key": key,
                    "prompt": prompt,
                    "mentions": [
                        {
                            "start": start,
                            "stop": stop,
                            "name": name,
                            "source": sources[name],
                            "link": None,
                        }
                        for start, stop, name in spans
                    ],
                }
            )
    return result


def apply_review(db: Db, project: str, review: list[dict]) -> None:
    """Reject incomplete or stale approvals before changing any rows."""
    current = candidates(db, project)
    for row, original in zip(review, current, strict=True):
        for choice, source in zip(row["mentions"], original["mentions"], strict=True):
            if not isinstance(choice["link"], bool):
                raise ValueError("Set every link decision to true or false")
            source["link"] = choice["link"]
    if current != review:
        raise ValueError("Project changed or review edited. Export it again.")
    for row in current:
        spans = [(m["start"], m["stop"], m["name"]) for m in row["mentions"] if m["link"]]
        if not spans:
            continue
        prompt = explicit_links(row["prompt"], spans)
        if len(prompt) > (20_000 if row["kind"] == "node" else 4000):
            raise ValueError(f"Shorten the prompt for {row['key']} before converting")
        if row["kind"] == "node":
            sql = "UPDATE nodes SET prompt = ? WHERE project_id = ? AND id = ?"
        else:
            sql = "UPDATE step_runs SET prompt = ? WHERE project_id = ? AND step = ?"
        if db.execute(sql, (prompt, project, row["key"])).rowcount != 1:
            raise ValueError("Missing target")
    if current:
        GraphMixin.sync_links(db, project)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["export", "apply"])
    parser.add_argument("project")
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        db = Db(conn)
        if args.action == "export":
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            rows = candidates(db, args.project)
            with args.file.open("x", encoding="utf-8") as target:
                os.fchmod(target.fileno(), 0o600)
                json.dump(
                    {"project": args.project, "rows": rows},
                    target,
                    ensure_ascii=False,
                    indent=2,
                )
            print(f"{len(rows)} prompt(s) to review")
        else:
            conn.execute("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE")
            data = json.loads(args.file.read_text(encoding="utf-8"))
            if data["project"] != args.project:
                raise ValueError("Wrong project")
            apply_review(db, args.project, data["rows"])


if __name__ == "__main__":
    main()
