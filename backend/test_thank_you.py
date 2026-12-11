import smtplib
from unittest.mock import MagicMock

import pytest

from backend import thank_you


@pytest.mark.parametrize('kind,wording', [('donation', 'donating to'), ('purchase', 'purchasing from')])
@pytest.mark.parametrize('security', ['starttls', 'ssl'])
def test_email_sender_content_and_transport(monkeypatch, kind, wording, security):
    monkeypatch.setenv('SMTP_HOST', 'smtp.example.com')
    monkeypatch.setenv('SMTP_SECURITY', security)
    monkeypatch.delenv('SMTP_PORT', raising=False)
    monkeypatch.setenv('SMTP_USERNAME', 'mail-user')
    monkeypatch.setenv('SMTP_PASSWORD', 'test-password')
    transport = MagicMock()
    smtp = transport.return_value.__enter__.return_value
    monkeypatch.setattr(thank_you.smtplib, 'SMTP_SSL' if security == 'ssl' else 'SMTP', transport)
    thank_you.send('recipient@example.com', kind)
    message = smtp.send_message.call_args.args[0]
    assert str(message['From']) == 'Thrift for Good <hello@thriftforgood.org>'
    assert message['To'] == 'recipient@example.com'
    assert message['Subject'] == f'Thank you for {wording} Thrift for Good'
    assert f'Thank you for {wording} Thrift for Good!' in message.get_content()
    assert 'cause' not in message.get_content().lower()
    smtp.login.assert_called_once_with('mail-user', 'test-password')
    assert transport.call_args.args == ('smtp.example.com', 465 if security == 'ssl' else 587)
    assert smtp.starttls.called == (security == 'starttls')


def test_missing_configuration_and_failure_do_not_raise(monkeypatch, caplog):
    transport = MagicMock(side_effect=smtplib.SMTPException('private provider details'))
    monkeypatch.setattr(thank_you.smtplib, 'SMTP', transport)
    monkeypatch.delenv('SMTP_HOST', raising=False)
    thank_you.send('private@example.com', 'donation')
    transport.assert_not_called()
    monkeypatch.setenv('SMTP_HOST', 'smtp.example.com')
    monkeypatch.setenv('SMTP_SECURITY', 'starttls')
    thank_you.send('private@example.com', 'purchase')
    assert 'delivery failed' in caplog.text
    assert 'private@example.com' not in caplog.text
    assert 'private provider details' not in caplog.text
