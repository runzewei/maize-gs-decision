"""Campus/VPN web gateway. Each account gets its own analysis container and volume."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import nativeauthenticator

sys.path.insert(0, str(Path(__file__).parent))
from auth import MaizeAuthenticator


def required(name: str) -> str:
    value = os.environ.get(name, '').strip()
    if not value:
        raise RuntimeError(f'缺少服务器配置 {name}')
    return value


public_url = required('GS_PUBLIC_URL').rstrip('/')
if not public_url.startswith('https://'):
    raise RuntimeError('GS_PUBLIC_URL 必须使用 HTTPS')
for name in ('GS_AUTH_SECRET', 'GS_DEMO_PASSWORD', 'GS_USER_IMAGE'):
    required(name)
if os.environ['GS_AUTH_SECRET'].startswith('replace-') or len(os.environ['GS_AUTH_SECRET']) < 32:
    raise RuntimeError('请用 openssl rand -hex 32 生成 GS_AUTH_SECRET')
email_signup = os.environ.get('GS_EMAIL_SIGNUP_ENABLED', '0').strip() == '1'
if email_signup:
    for name in ('GS_SMTP_HOST', 'GS_SMTP_USER', 'GS_SMTP_PASSWORD', 'GS_SMTP_FROM'):
        required(name)
    if os.environ.get('GS_SMTP_MODE', 'ssl').lower() not in {'ssl', 'starttls'}:
        raise RuntimeError('GS_SMTP_MODE 只能为 ssl 或 starttls')

c = get_config()  # noqa: F821 - supplied by JupyterHub
c.JupyterHub.authenticator_class = MaizeAuthenticator
c.JupyterHub.template_paths = [str(Path(nativeauthenticator.__file__).parent / 'templates')]
c.JupyterHub.spawner_class = 'dockerspawner.DockerSpawner'
c.JupyterHub.bind_url = 'http://0.0.0.0:8000'
c.JupyterHub.hub_ip = '0.0.0.0'
c.JupyterHub.hub_connect_url = 'http://hub:8081'
c.JupyterHub.db_url = 'sqlite:////srv/jupyterhub/data/jupyterhub.sqlite'
c.JupyterHub.cookie_secret_file = '/srv/jupyterhub/data/jupyterhub_cookie_secret'
c.Authenticator.allow_all = True
c.MaizeAuthenticator.open_signup = False
c.MaizeAuthenticator.enable_signup = email_signup
c.MaizeAuthenticator.ask_email_on_signup = True
c.MaizeAuthenticator.allow_self_approval_for = r'^[^@\s]+@[^@\s]+\.[^@\s]+$'
c.MaizeAuthenticator.secret_key = os.environ['GS_AUTH_SECRET']
c.MaizeAuthenticator.minimum_password_length = 9
c.MaizeAuthenticator.allowed_failed_logins = 5
c.MaizeAuthenticator.seconds_before_next_try = 900
if email_signup:
    c.MaizeAuthenticator.self_approval_email = (
        os.environ['GS_SMTP_FROM'],
        '玉米耐密基因组选择智能决策系统：验证邮箱',
        f'请打开以下链接完成邮箱验证：\n{public_url}' + '{approval_url}\n'
        '如果您未注册，请忽略此邮件。链接 15 分钟内有效。',
    )

c.DockerSpawner.image = os.environ['GS_USER_IMAGE']
c.DockerSpawner.network_name = 'maizegs_network'
c.DockerSpawner.use_internal_ip = True
c.DockerSpawner.remove = True
c.DockerSpawner.volumes = {'maizegs-work-{username}': '/workspace'}
c.DockerSpawner.mem_limit = os.environ.get('GS_USER_MEMORY', '24G')
c.DockerSpawner.cpu_limit = float(os.environ.get('GS_USER_CPUS', '8'))
c.Spawner.cmd = 'jupyter-standaloneproxy'
c.Spawner.args = ['--', 'bash', '/opt/app/deployment/server/start_user_web.sh', '--port={port}']
c.Spawner.default_url = '/'
c.Spawner.http_timeout = 180
c.Spawner.start_timeout = 240
