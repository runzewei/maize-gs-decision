"""Verified-email login with an explicitly seeded non-admin demo account."""
from __future__ import annotations

import os
import smtplib
import ssl
from email.message import EmailMessage

import bcrypt
from nativeauthenticator import NativeAuthenticator
from nativeauthenticator.orm import UserInfo
from tornado import web


class MaizeAuthenticator(NativeAuthenticator):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        password = os.environ.get('GS_DEMO_PASSWORD', '')
        if password and not self.user_exists('test'):
            self.db.add(UserInfo(username='test',
                                 password=bcrypt.hashpw(password.encode(), bcrypt.gensalt()),
                                 is_authorized=True))
            self.db.commit()

    def send_approval_email(self, dest, url):
        host = os.environ['GS_SMTP_HOST']
        port = int(os.environ.get('GS_SMTP_PORT', '465'))
        mode = os.environ.get('GS_SMTP_MODE', 'ssl').lower()
        if mode not in {'ssl', 'starttls'}:
            raise RuntimeError('GS_SMTP_MODE 只能为 ssl 或 starttls')
        message = EmailMessage()
        message['From'] = self.self_approval_email[0]
        message['To'] = dest
        message['Subject'] = self.self_approval_email[1]
        message.set_content(self.self_approval_email[2].format(approval_url=url))
        try:
            context = ssl.create_default_context()
            client_class = smtplib.SMTP_SSL if mode == 'ssl' else smtplib.SMTP
            options = {'context': context} if mode == 'ssl' else {}
            with client_class(host, port, timeout=20, **options) as smtp:
                if mode == 'starttls':
                    smtp.starttls(context=context)
                smtp.login(os.environ['GS_SMTP_USER'], os.environ['GS_SMTP_PASSWORD'])
                smtp.send_message(message)
        except Exception as error:
            self.log.error('邮箱验证邮件发送失败：%s', error)
            raise web.HTTPError(503, reason='验证邮件发送失败，请联系管理员') from error
