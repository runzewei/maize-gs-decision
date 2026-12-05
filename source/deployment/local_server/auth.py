"""NativeAuthenticator with a reserved demo name and namespaced Linux users."""
from __future__ import annotations

from deployment.server.auth import MaizeAuthenticator
from deployment.local_server.account_names import valid_account_name


class LocalMaizeAuthenticator(MaizeAuthenticator):
    def validate_username(self, username):
        # LocalProcessSpawner executes as the matching UNIX account. Never allow
        # a web signup to select an existing administrator/service account.
        return valid_account_name(username) and super().validate_username(username)

    def create_user(self, username, password, **kwargs):
        # The public demo account is seeded by the administrator only.
        if self.normalize_username(username) == 'test':
            return None
        return super().create_user(username, password, **kwargs)
