"""Tests for the Gmail Sender sending logic, with SMTP mocked (no network)."""

import importlib.util
import smtplib
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "components" / "email" / "gmail_sender.py"
_spec = importlib.util.spec_from_file_location("gmail_sender", _PATH)
gmail_sender = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gmail_sender)
send_gmail = gmail_sender.send_gmail

PASSWORD = "abcd efgh ijkl mnop"


class FakeSMTP:
    """Records what the component does with smtplib.SMTP_SSL."""

    instances: list["FakeSMTP"] = []

    def __init__(self, host, port, timeout=None, *, login_error=None, send_error=None, refused=None):
        self.host, self.port, self.timeout = host, port, timeout
        self.login_error, self.send_error, self.refused = login_error, send_error, refused or {}
        self.logged_in_as = None
        self.sent = []
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def login(self, user, password):
        if self.login_error:
            raise self.login_error
        self.logged_in_as = (user, password)

    def send_message(self, msg, from_addr=None, to_addrs=None):
        if self.send_error:
            raise self.send_error
        self.sent.append((msg, from_addr, to_addrs))
        return self.refused


@pytest.fixture(autouse=True)
def _reset():
    FakeSMTP.instances.clear()


def factory(**kwargs):
    return lambda host, port, timeout=None: FakeSMTP(host, port, timeout, **kwargs)


def call(smtp_factory=None, **overrides):
    args = {
        "sender": "support@gmail.com",
        "app_password": PASSWORD,
        "to": "emma@example.com",
        "subject": "Update on ticket #4",
        "body": "Hello Emma,\n\nWe are on it.\n\nSupport Team",
        "mode": "demo",
        "demo_redirect_to": "rep@gmail.com",
        "smtp_factory": smtp_factory or factory(),
    }
    args.update(overrides)
    return send_gmail(**args)


def test_demo_mode_redirects_and_reports_acceptance_not_delivery():
    result = call()

    assert result.startswith("EMAIL_ACCEPTED:")
    assert "emma@example.com" in result
    assert "redirected to the demo inbox" in result
    assert "delivery is not confirmed" in result
    assert "delivered" not in result.replace("delivery", "")

    (smtp,) = FakeSMTP.instances
    assert (smtp.host, smtp.port, smtp.timeout) == ("smtp.gmail.com", 465, 15)
    assert smtp.logged_in_as == ("support@gmail.com", "abcdefghijklmnop")  # spaces removed
    msg, from_addr, to_addrs = smtp.sent[0]
    assert to_addrs == ["rep@gmail.com"]
    assert msg["To"] == "rep@gmail.com"
    assert msg["Subject"] == "[DEMO to emma@example.com] Update on ticket #4"
    assert msg["X-Intended-Recipient"] == "emma@example.com"
    assert "meant for emma@example.com" in msg.get_content()


def test_live_mode_sends_to_the_real_recipient():
    result = call(mode="live", demo_redirect_to="")

    assert result.startswith("EMAIL_ACCEPTED:")
    assert "redirected" not in result
    msg, _, to_addrs = FakeSMTP.instances[0].sent[0]
    assert to_addrs == ["emma@example.com"]
    assert msg["Subject"] == "Update on ticket #4"
    assert msg["X-Intended-Recipient"] is None


def test_empty_mode_defaults_to_demo():
    call(mode="")
    _, _, to_addrs = FakeSMTP.instances[0].sent[0]
    assert to_addrs == ["rep@gmail.com"]


@pytest.mark.parametrize("redirect", ["", "   "])
def test_demo_mode_without_redirect_never_connects(redirect):
    result = call(demo_redirect_to=redirect)

    assert result == "EMAIL_FAILED: demo mode needs DEMO_REDIRECT_TO; nothing was sent"
    assert FakeSMTP.instances == []


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"to": "not-an-address"}, "invalid recipient address"),
        ({"to": "a@example.com, b@example.com"}, "invalid recipient address"),
        ({"to": "emma@example.com\nBcc: x@example.com"}, "invalid recipient address"),
        ({"subject": "  "}, "the subject is empty"),
        ({"subject": "Hi\nBcc: x@example.com"}, "single line"),
        ({"body": ""}, "the body is empty"),
        ({"mode": "prod"}, "EMAIL_MODE must be"),
        ({"demo_redirect_to": "nope"}, "DEMO_REDIRECT_TO is not a valid"),
        ({"app_password": ""}, "credentials are not configured"),
        ({"sender": ""}, "credentials are not configured"),
    ],
)
def test_invalid_input_fails_before_connecting(overrides, reason):
    result = call(**overrides)

    assert result.startswith("EMAIL_FAILED:")
    assert reason in result
    assert result.endswith("nothing was sent")
    assert FakeSMTP.instances == []


def test_authentication_failure_is_reported_without_the_password():
    error = smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted")
    result = call(smtp_factory=factory(login_error=error))

    assert result.startswith("EMAIL_FAILED: Gmail rejected the sign-in")
    assert "abcd" not in result


def test_refused_recipient_is_reported():
    error = smtplib.SMTPRecipientsRefused({"rep@gmail.com": (550, b"no such user")})
    result = call(smtp_factory=factory(send_error=error))
    assert result.startswith("EMAIL_FAILED: Gmail refused the recipient rep@gmail.com")


def test_partially_refused_send_is_a_failure():
    result = call(smtp_factory=factory(refused={"rep@gmail.com": (550, b"no")}))
    assert result.startswith("EMAIL_FAILED: Gmail refused the recipient")


def test_timeout_is_reported():
    def timing_out(host, port, timeout=None):
        raise TimeoutError("timed out")

    result = call(smtp_factory=timing_out)
    assert result.startswith("EMAIL_FAILED: timed out connecting to smtp.gmail.com")


def test_unexpected_smtp_error_never_echoes_the_password():
    error = smtplib.SMTPException(f"weird failure mentioning {PASSWORD.replace(' ', '')}")
    result = call(smtp_factory=factory(send_error=error))

    assert result.startswith("EMAIL_FAILED: Gmail SMTP error")
    assert "abcdefghijklmnop" not in result
    assert "***" in result
