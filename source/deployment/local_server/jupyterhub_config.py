"""HTTPS JupyterHub with verified email and private Linux user processes."""
from __future__ import annotations

import os
import pwd
import subprocess
import sys
from pathlib import Path

import nativeauthenticator

SOURCE_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SOURCE_ROOT))
from deployment.local_server.auth import LocalMaizeAuthenticator
from deployment.local_server.account_names import valid_account_name, unix_account_name
from deployment.local_server.spawner import MaizeLocalProcessSpawner


def required(name: str) -> str:
    value = os.environ.get(name, '').strip()
    if not value or value.startswith('REPLACE_'):
        raise RuntimeError(f'缺少本机服务器配置 {name}')
    return value


public_url = required('GS_PUBLIC_URL').rstrip('/')
if not public_url.startswith('https://'):
    raise RuntimeError('GS_PUBLIC_URL 必须使用 HTTPS')
secret = required('GS_AUTH_SECRET')
if len(secret) < 32 or secret.startswith('replace-'):
    raise RuntimeError('请用 openssl rand -hex 32 生成 GS_AUTH_SECRET')
required('GS_DEMO_PASSWORD')
users_root_raw = Path(required('GS_USERS_ROOT'))
if users_root_raw.is_symlink():
    raise RuntimeError('GS_USERS_ROOT 不能是软链接')
users_root = users_root_raw.resolve()
python = Path(required('GS_CONDA_PYTHON')).resolve()
archive = Path(required('GS_SOURCE_ARCHIVE')).resolve()
seed_inputs = Path(required('GS_SEED_INPUT_DIR')).resolve()
seed_index = Path(required('GS_SEED_INDEX_DIR')).resolve()
papers = Path(required('GS_PAPERS_DIR')).resolve()
model = Path(required('GS_BGE_MODEL_DIR')).resolve()
cert_dir = SOURCE_ROOT / 'deployment' / 'server' / 'certs'
for path in (python, archive, seed_inputs, seed_index, papers, model,
             cert_dir / 'fullchain.pem', cert_dir / 'privkey.pem'):
    if not path.exists():
        raise RuntimeError(f'缺少本机服务器文件或目录: {path}')
users_root.mkdir(mode=0o711, parents=True, exist_ok=True)
users_root.chmod(0o711)
hub_data = users_root / 'hub-data'
hub_data.mkdir(mode=0o700, exist_ok=True)
hub_data.chmod(0o700)
email_signup = os.environ.get('GS_EMAIL_SIGNUP_ENABLED', '0').strip() == '1'
if email_signup:
    for name in ('GS_SMTP_HOST', 'GS_SMTP_USER', 'GS_SMTP_PASSWORD', 'GS_SMTP_FROM'):
        required(name)
    if os.environ.get('GS_SMTP_MODE', 'ssl').lower() not in {'ssl', 'starttls'}:
        raise RuntimeError('GS_SMTP_MODE 只能为 ssl 或 starttls')


def prepare_user(spawner):
    username = spawner.user.name
    if not valid_account_name(username):
        raise RuntimeError('用户名必须以 gs_ 开头，仅使用小写字母、数字和下划线')
    system_username = unix_account_name(username)
    home = users_root / username
    try:
        account = pwd.getpwnam(system_username)
    except KeyError:
        subprocess.run(['useradd', '-U', '-M', '-d', str(home),
                        '-s', '/usr/bin/nologin', system_username], check=True)
        account = pwd.getpwnam(system_username)
    if Path(account.pw_dir) != home or account.pw_uid == 0:
        raise RuntimeError(f'系统账号 {system_username} 已存在且不属于本平台')
    if home.is_symlink():
        raise RuntimeError('用户工作目录不能是软链接')
    home.mkdir(mode=0o700, exist_ok=True)
    os.chown(home, account.pw_uid, account.pw_gid)
    home.chmod(0o700)
    setup = SOURCE_ROOT / 'deployment' / 'local_server' / 'prepare_workspace.py'
    subprocess.run(['runuser', '-u', system_username, '--', str(python), str(setup),
                    '--home', str(home), '--archive', str(archive),
                    '--seed-inputs', str(seed_inputs), '--seed-index', str(seed_index),
                    '--papers', str(papers), '--model', str(model)],
                   check=True, timeout=1800)


c = get_config()  # noqa: F821 - supplied by JupyterHub
c.JupyterHub.authenticator_class = LocalMaizeAuthenticator
c.JupyterHub.template_paths = [str(Path(nativeauthenticator.__file__).parent / 'templates')]
c.JupyterHub.spawner_class = MaizeLocalProcessSpawner
c.JupyterHub.bind_url = 'https://0.0.0.0:8501'
c.JupyterHub.ssl_cert = str(cert_dir / 'fullchain.pem')
c.JupyterHub.ssl_key = str(cert_dir / 'privkey.pem')
c.JupyterHub.hub_ip = '127.0.0.1'
c.JupyterHub.db_url = f'sqlite:///{hub_data / "jupyterhub.sqlite"}'
c.JupyterHub.cookie_secret_file = str(hub_data / 'jupyterhub_cookie_secret')
c.Authenticator.allow_all = True
c.LocalMaizeAuthenticator.open_signup = False
c.LocalMaizeAuthenticator.enable_signup = email_signup
c.LocalMaizeAuthenticator.ask_email_on_signup = True
c.LocalMaizeAuthenticator.allow_self_approval_for = r'^[^@\s]+@[^@\s]+\.[^@\s]+$'
c.LocalMaizeAuthenticator.secret_key = secret
c.LocalMaizeAuthenticator.minimum_password_length = 9
c.LocalMaizeAuthenticator.allowed_failed_logins = 5
c.LocalMaizeAuthenticator.seconds_before_next_try = 900
if email_signup:
    c.LocalMaizeAuthenticator.self_approval_email = (
        os.environ['GS_SMTP_FROM'],
        '玉米耐密基因组选择智能决策系统：验证邮箱',
        f'请打开以下链接完成邮箱验证：\n{public_url}' + '{approval_url}\n'
        '如果您未注册，请忽略此邮件。链接 15 分钟内有效。',
    )
c.Spawner.ip = '127.0.0.1'
c.Spawner.cmd = [str(python.parent / 'jupyter-standaloneproxy')]
c.Spawner.args = ['--', 'bash', str(SOURCE_ROOT / 'deployment' / 'local_server' / 'start_user_web.sh'), '--port={port}']
c.Spawner.pre_spawn_hook = prepare_user
c.Spawner.environment = {
    'PATH': f'{python.parent}:/usr/local/bin:/usr/bin:/bin',
    'GS_WEB_AUTH_MODE': 'jupyterhub',
}
c.Spawner.default_url = '/'
c.Spawner.start_timeout = 1800
c.Spawner.http_timeout = 180
