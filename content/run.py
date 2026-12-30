"""CLI entry point for UNLXCK Content OS (`python -m content.run ...`).

Commands:
  init            Seed SQLite database from approved_18_posts.json (idempotent)
  status          Show queue summary and render status
  render          Render one post (--id UNLXCK-001) or all posts (--all)
  import-bank     Import an external/legacy JSON content bank into SQLite
  report          Generate weekly Markdown report (stdout or --out path)
  hash-password   Print a PBKDF2-SHA256 hash for CONTENT_DASHBOARD_PASSWORD_HASH
  health          Check HTTP /health endpoint for container healthchecks
  serve           Run the authenticated private content dashboard
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
import urllib.request
from pathlib import Path

from content.auth import DashboardAuth, hash_password
from content.db import ContentStore
from content.notion_sync import sync_strategy_from_notion
from content.render_queue import compute_render_hash, outputs_exist
from content.renderer import render_post_package
from content.server import ContentHTTPServer, enrich_post_assets
from content.templates import CONTENT_DIR

DEFAULT_BANK = CONTENT_DIR / "bank" / "approved_18_posts.json"
STORY_BANK = CONTENT_DIR / "bank" / "story_templates.json"


def _resolve_data_dir(arg_dir: str | None) -> Path:
    raw = arg_dir or os.environ.get("CONTENT_DATA_DIR") or str(CONTENT_DIR / "data")
    return Path(raw).resolve()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m content.run")
    parser.add_argument("--data-dir", default=None, help="Path to data directory (SQLite + packages)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="Seed SQLite database with approved 18-post bank")
    p_init.add_argument("--bank", default=str(DEFAULT_BANK))
    p_init.add_argument("--overwrite", action="store_true")

    sub.add_parser("status", help="Show queue counts and render status")

    p_render = sub.add_parser("render", help="Render post PNGs and package files")
    p_render.add_argument("--id", default=None, help="Specific content_id (e.g. UNLXCK-001)")
    p_render.add_argument("--all", action="store_true", help="Render all posts in SQLite")
    p_render.add_argument("--force", action="store_true", help="Re-render even if unchanged")

    sub.add_parser("sync-notion", help="Sync strategic Notion docs into SQLite (read-only)")

    p_gen = sub.add_parser("generate-week", help="Generate next week's content slate into ready_for_review")
    p_gen.add_argument("--week", default=None, help="ISO week key e.g. 2027-W01 (default: current week)")
    p_gen.add_argument("--model", default=None, help="Override LLM model ID")
    p_gen.add_argument("--force", action="store_true", help="Allow generating another variant for an existing week")
    p_gen.add_argument("--no-story", action="store_true", help="Skip companion Story draft")

    p_bake = sub.add_parser("bakeoff", help="Run multi-model comparison and print actual token costs")
    p_bake.add_argument("--models", default="", help="Comma-separated model IDs to compare")

    p_import = sub.add_parser("import-bank", help="Import external JSON content bank")
    p_import.add_argument("json_path")
    p_import.add_argument("--overwrite", action="store_true")

    p_report = sub.add_parser("report", help="Generate weekly Markdown report")
    p_report.add_argument("--out", default=None)

    p_hash = sub.add_parser("hash-password", help="Generate PBKDF2 password hash for .env")
    p_hash.add_argument("--password", default=None)

    p_health = sub.add_parser("health", help="Probe local server /health")
    p_health.add_argument("--port", type=int, default=int(os.environ.get("CONTENT_PORT", "8090")))

    p_serve = sub.add_parser("serve", help="Start authenticated private web dashboard")
    p_serve.add_argument("--host", default=os.environ.get("CONTENT_HOST", "127.0.0.1"))
    p_serve.add_argument("--port", type=int, default=int(os.environ.get("CONTENT_PORT", "8090")))
    p_serve.add_argument("--no-seed", action="store_true")
    p_serve.add_argument("--no-auto-render", action="store_true")

    args = parser.parse_args(argv)

    if args.cmd == "hash-password":
        pw = args.password or getpass.getpass("Enter dashboard password (min 8 chars): ")
        print(hash_password(pw))
        return 0

    if args.cmd == "health":
        url = f"http://127.0.0.1:{args.port}/health"
        with urllib.request.urlopen(url, timeout=5) as resp:
            if resp.status == 200:
                return 0
        return 1

    data_dir = _resolve_data_dir(args.data_dir)
    store = ContentStore(data_dir / "content.db")

    try:
        if args.cmd == "init":
            added = store.seed_from_json(Path(args.bank), overwrite=args.overwrite)
            print(f"Initialized {data_dir / 'content.db'} ({added} posts seeded).")
            return 0

        if args.cmd == "import-bank":
            added = store.seed_from_json(Path(args.json_path), overwrite=args.overwrite)
            print(f"Imported {added} posts into {data_dir / 'content.db'}.")
            return 0

        if args.cmd == "sync-notion":
            res = sync_strategy_from_notion(store)
            for doc in res["synced"]:
                print(f"Synced {doc['doc_key']} -> {doc['title']} ({doc['chars']} chars)")
            for err in res["errors"]:
                print(f"Error syncing {err['doc_key']}: {err['error']}", file=sys.stderr)
            return 0 if not res["errors"] else 1

        if args.cmd == "generate-week":
            from content.generator import generate_week

            store.seed_default_media()
            res = generate_week(
                store,
                week_key=args.week,
                model=args.model,
                include_story=not args.no_story,
                force=args.force,
                data_dir=data_dir,
            )
            u = res["usage"]
            print(
                f"Generated {len(res['created'])} posts for {res['week_key']} via {res['model']} "
                f"(in={u['input_tokens']} out={u['output_tokens']} est=${u['estimated_usd']:.4f})"
            )
            for p in res["created"]:
                print(f"  - {p['content_id']} [{p['day_slot']}] {p['hook']}")
            return 0

        if args.cmd == "bakeoff":
            import json
            from content.generator import run_model_bakeoff

            models = [m.strip() for m in args.models.split(",") if m.strip()] or None
            res = run_model_bakeoff(store, models=models)
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0

        if args.cmd == "status":
            if store.summary_counts()["total"] == 0 and DEFAULT_BANK.is_file():
                store.seed_from_json(DEFAULT_BANK)
            counts = store.summary_counts()
            posts = [enrich_post_assets(p, data_dir) for p in store.list_posts()]
            rendered = sum(1 for p in posts if p["has_render"])
            strat = len(store.list_strategy_docs())
            print(f"Database: {data_dir / 'content.db'}")
            print(f"Total posts: {counts['total']} (rendered: {rendered}/{counts['total']})")
            print(f"Synced Notion strategy docs: {strat}")
            for st, n in counts["by_status"].items():
                print(f"  {st}: {n}")
            return 0

        if args.cmd == "render":
            if store.summary_counts()["total"] == 0 and DEFAULT_BANK.is_file():
                store.seed_from_json(DEFAULT_BANK)
            targets = []
            if args.id:
                p = store.get_post(args.id)
                if not p:
                    print(f"Error: post {args.id!r} not found.", file=sys.stderr)
                    return 1
                targets = [p]
            elif args.all:
                targets = store.list_posts()
            else:
                print("Specify --id <CONTENT_ID> or --all.", file=sys.stderr)
                return 1

            for p in targets:
                cid = p["content_id"]
                h = compute_render_hash(p)
                if not args.force and p.get("render_hash") == h and outputs_exist(p, data_dir):
                    store.set_render_state(cid, status="skipped", error="", render_hash=h)
                    print(f"Skipped {cid} (unchanged)")
                    continue
                try:
                    manifest = render_post_package(p, data_dir)
                    store.mark_rendered(cid, render_hash=h)
                    print(
                        f"Rendered {cid} -> {len(manifest['slides'])} slide(s)"
                        + (f" + {manifest['reel_cover']}" if manifest["reel_cover"] else "")
                    )
                except Exception as exc:
                    store.set_render_state(cid, status="error", error=str(exc)[-500:])
                    print(f"Error rendering {cid}: {exc}", file=sys.stderr)
                    if args.id:
                        return 1
            return 0

        if args.cmd == "report":
            md = store.generate_weekly_report()
            if args.out:
                Path(args.out).write_text(md, encoding="utf-8")
                print(f"Wrote report to {args.out}")
            else:
                print(md)
            return 0

        if args.cmd == "serve":
            if not args.no_seed and store.summary_counts()["total"] == 0 and DEFAULT_BANK.is_file():
                store.seed_from_json(DEFAULT_BANK)
            if not args.no_seed and STORY_BANK.is_file():
                store.seed_from_json(STORY_BANK, overwrite=False)
            poc_bank = CONTENT_DIR / "bank" / "poc_posts.json"
            if not args.no_seed and poc_bank.is_file():
                store.seed_from_json(poc_bank, overwrite=False)
            if not args.no_seed:
                store.seed_default_media()
            auth = DashboardAuth()
            auto_render = not args.no_auto_render
            httpd = ContentHTTPServer(
                (args.host, args.port),
                store=store,
                data_dir=data_dir,
                auth=auth,
                auto_render=auto_render,
            )
            if auto_render:
                queued = httpd.render_worker.enqueue_missing()
                print(
                    f"Auto-render queue: {len(queued['queued'])} queued, {len(queued['skipped'])} unchanged/skipped"
                )
            print(f"UNLXCK Content OS dashboard listening on http://{args.host}:{args.port}")
            try:
                httpd.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                httpd.server_close()
            return 0
    finally:
        store.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
