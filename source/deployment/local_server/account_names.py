"""Names admitted by the Linux-backed web gateway."""
from __future__ import annotations

import re


def valid_account_name(username: str) -> bool:
    return username == 'test' or bool(re.fullmatch(r'gs_[a-z][a-z0-9_]{1,23}', username))


def unix_account_name(username: str) -> str:
    """Keep the public demo login separate from any pre-existing UNIX test user."""
    if not valid_account_name(username):
        raise ValueError('Invalid MaizeGS account name')
    return 'maizegs_demo' if username == 'test' else username
