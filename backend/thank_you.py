"""Transactional thank-you messages, sent after records have committed."""
import logging
import os
import smtplib
import ssl
from email.message import EmailMessage

logger = logging.getLogger(__name__)
SENDER = 'hello@thriftforgood.org'


def send(recipient: str, kind: str):
    host = os.getenv('SMTP_HOST', '').strip()
    if not host:
        logger.warning('Thank-you email skipped: SMTP_HOST is not configured.')
        return
    message = EmailMessage()
    message['From'] = f'Thrift for Good <{SENDER}>'
    message['To'] = recipient
    if kind == 'donation':
        message['Subject'] = 'Thank you for donating to Thrift for Good'
        body = 'Thank you for donating to Thrift for Good!'
    else:
        message['Subject'] = 'Thank you for purchasing from Thrift for Good'
        body = 'Thank you for purchasing from Thrift for Good!'
    message.set_content(f'{body}\n\nWe appreciate your support.\n\nThe Thrift for Good team\n')
    try:
        security = os.getenv('SMTP_SECURITY', 'starttls').lower()
        if security not in {'starttls', 'ssl'}:
            raise ValueError('SMTP_SECURITY must be starttls or ssl')
        port = int(os.getenv('SMTP_PORT') or ('465' if security == 'ssl' else '587'))
        context = ssl.create_default_context()
        transport = smtplib.SMTP_SSL if security == 'ssl' else smtplib.SMTP
        options = {'context': context} if security == 'ssl' else {}
        with transport(host, port, timeout=15, **options) as smtp:
            if security == 'starttls':
                smtp.starttls(context=context)
            username = os.getenv('SMTP_USERNAME', '').strip()
            if username:
                smtp.login(username, os.environ['SMTP_PASSWORD'])
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException, ValueError, KeyError):
        # Avoid logging recipient addresses, credentials, or provider error payloads.
        logger.error('Thank-you email delivery failed; check SMTP configuration and provider logs.')
