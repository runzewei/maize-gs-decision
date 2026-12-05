"""Run the public demo as a dedicated UNIX user, never as a host account."""
from __future__ import annotations

import pwd

from jupyterhub.spawner import LocalProcessSpawner, set_user_setuid

from deployment.local_server.account_names import unix_account_name


class MaizeLocalProcessSpawner(LocalProcessSpawner):
    def make_preexec_fn(self, name):
        return set_user_setuid(unix_account_name(name))

    def user_env(self, env):
        account = pwd.getpwnam(unix_account_name(self.user.name))
        env['USER'] = account.pw_name
        if account.pw_dir:
            env['HOME'] = account.pw_dir
        if account.pw_shell:
            env['SHELL'] = account.pw_shell
        return env
