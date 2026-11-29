"""Publish a finished project as a demo: a snapshot of its workflow, nodes,
links and each node's chosen take, with copies of the media, that signed-out
visitors play through. Publishing the same name again replaces it.

Everything in the snapshot becomes public: check the project's text, prompts,
images and videos first.

Local (from this database to itself):

    cd backend
    docker compose exec api python -m canvas_api.publish_demo \\
      --project prj_... --slug product-ad

To the deployed app, once its API is running this version: set
TARGET_DATABASE_URL to the Supabase string and give --bucket, with Google
credentials as in copy_local_data.py:

    docker compose run --rm -T \\
      -v "$HOME/.config/gcloud:/home/app/.config/gcloud:ro" \\
      -v ../data:/app/data \\
      -e TARGET_DATABASE_URL -e GOOGLE_CLOUD_PROJECT=flowui-studio \\
      api python -m canvas_api.publish_demo --project prj_... \\
        --slug product-ad --bucket flowui-studio.firebasestorage.app

Add --dry-run to only see what it would publish.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import PurePath

from .config import Settings
from .contract import ProjectGraph, Viewport
from .files import Files, UrlSigner, delete_all, make_files
from .ids import new_id
from .store import Store
from .store.demos import DEMO_SLUG, demo_key


def snapshot(
    store: Store, project_id: str
) -> tuple[ProjectGraph, list[tuple[str, str, str, str]]]:
    """The demo made of a project, and the files it needs: (new asset id,
    mime, new filename, the project's file key). Nothing that names a person
    or the project's history comes along."""
    graph = store.get_graph(project_id)
    chosen = {n.selected_output_id for n in graph.nodes}
    outputs, files = [], []
    for output in graph.outputs:
        if output.id not in chosen:
            continue
        asset = output.asset
        if asset:
            _, key = store.asset_file(asset.id)
            copy_id = new_id("ast")
            filename = f"{copy_id}{PurePath(key).suffix}"
            files.append((copy_id, asset.mime, filename, key))
            asset = asset.model_copy(update={"id": copy_id, "url": ""})
        outputs.append(output.model_copy(update={"asset": asset, "job_id": None}))
    project = graph.project.model_copy(
        update={
            "id": "prj_demo",
            "collection_id": "col_demo",
            "viewport": Viewport(x=40, y=40, zoom=0.45),
        }
    )
    demo = ProjectGraph(
        project=project,
        nodes=[n.model_copy(update={"project_id": project.id}) for n in graph.nodes],
        edges=[e.model_copy(update={"project_id": project.id}) for e in graph.edges],
        outputs=outputs,
    )
    return demo, files


def publish(
    source: Store,
    target: Store,
    target_files: Files,
    made: tuple[ProjectGraph, list[tuple[str, str, str, str]]],
    slug: str,
) -> None:
    """Copy a snapshot's files, then save it; a failure leaves the old demo."""
    demo, files = made
    written: list[str] = []
    try:
        for _, mime, filename, key in files:
            target_files.write(demo_key(filename), source.files.read(key), mime)
            written.append(demo_key(filename))
        old = target.save_demo(slug, demo, [(i, mime, name) for i, mime, name, _ in files])
    except BaseException:
        delete_all(target_files, written)
        raise
    delete_all(target_files, old)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--project", required=True, help="the finished project's id")
    parser.add_argument("--slug", required=True, help="the demo's name, e.g. product-ad")
    parser.add_argument("--bucket", default="", help="target bucket ('' = same files)")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if not re.fullmatch(DEMO_SLUG, args.slug):
        print("A slug is 1 to 40 of a-z, 0-9 and -.", file=sys.stderr)
        return 2

    settings = Settings.from_env()
    files = make_files(settings.storage, settings.bucket, settings.data_dir)
    signer = UrlSigner(settings.url_secret)
    source = Store(settings.database_url, files, signer)

    made = snapshot(source, args.project)
    demo, needed = made
    unfinished = [n.name or n.id for n in demo.nodes if not n.selected_output_id]
    print(f"{demo.project.name}: {len(demo.nodes)} nodes, {len(needed)} files")
    if unfinished:
        print(f"These have no output yet: {', '.join(unfinished)}", file=sys.stderr)
        return 1
    if args.dry_run:
        return 0

    target_url = os.environ.get("TARGET_DATABASE_URL", "")
    if bool(target_url) != bool(args.bucket):
        print("Give both TARGET_DATABASE_URL and --bucket, or neither.", file=sys.stderr)
        return 2
    target_files = make_files("gcs", args.bucket, settings.data_dir) if args.bucket else files
    target = Store(target_url, target_files, signer) if target_url else source
    publish(source, target, target_files, made, args.slug)
    print(f"Published as {args.slug}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
