#!/usr/bin/env python3
"""Daily retention for isolated JupyterHub workspaces."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SOURCE_ROOT))
from decision.retention import prune_runs, prune_uploads

USER = re.compile(r'^(?:test|gs_[a-z0-9_]+)$')


def cleanup(users_root: Path, days: int = 30, dry_run: bool = False) -> dict:
    if days < 1:
        raise ValueError('保留天数必须大于 0')
    if users_root.is_symlink() or not users_root.is_dir():
        raise ValueError('GS_USERS_ROOT 不存在或是软链接')
    report = {}
    for home in sorted(users_root.iterdir()):
        if not USER.fullmatch(home.name) or home.is_symlink() or not home.is_dir():
            continue
        app = home / 'app'
        if app.is_symlink() or not app.is_dir():
            continue
        runs = prune_runs(app, days=days, dry_run=dry_run)
        uploads = prune_uploads(app, days=days, dry_run=dry_run)
        if runs or uploads:
            report[home.name] = {'runs': runs, 'uploads': uploads}
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--users-root', type=Path, default=os.getenv('GS_USERS_ROOT'))
    parser.add_argument('--days', type=int, default=int(os.getenv('GS_RUN_RETENTION_DAYS', '30')))
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    if args.users_root is None:
        parser.error('缺少 --users-root 或 GS_USERS_ROOT')
    print(json.dumps({'dry_run': args.dry_run, 'days': args.days,
                      'deleted': cleanup(args.users_root, args.days, args.dry_run)},
                     ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
