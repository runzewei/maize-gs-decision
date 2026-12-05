#!/usr/bin/env python3
"""Send an opt-in SMTP smoke test to the configured sender address."""
from __future__ import annotations

import os
import smtplib
import ssl
from email.message import EmailMessage


def main() -> None:
    host = os.environ['GS_SMTP_HOST']
    port = int(os.environ.get('GS_SMTP_PORT', '465'))
    mode = os.environ.get('GS_SMTP_MODE', 'ssl').lower()
    sender = os.environ['GS_SMTP_FROM']
    user = os.environ['GS_SMTP_USER']
    password = os.environ['GS_SMTP_PASSWORD']
    if mode not in {'ssl', 'starttls'}:
        raise ValueError('GS_SMTP_MODE must be ssl or starttls')
    message = EmailMessage()
    message['From'] = sender
    message['To'] = sender
    message['Subject'] = 'MaizeGS 邮箱验证发送测试'
    message.set_content('若收到这封邮件，MaizeGS 的 SMTP 登录与发信已通过。')
    context = ssl.create_default_context()
    client = smtplib.SMTP_SSL if mode == 'ssl' else smtplib.SMTP
    with client(host, port, timeout=20, context=context) if mode == 'ssl' else client(host, port, timeout=20) as smtp:
        if mode == 'starttls':
            smtp.starttls(context=context)
        smtp.login(user, password)
        smtp.send_message(message)
    print(f'SMTP 测试邮件已发送到 {sender}；请检查收件箱。')


if __name__ == '__main__':
    main()
