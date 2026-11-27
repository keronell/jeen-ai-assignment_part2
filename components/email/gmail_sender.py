"""Gmail Sender: a Langflow custom component that sends one email through Gmail SMTP.

Used by the Response agent in Tool Mode. The tool arguments are ``to``, ``subject`` and ``body``;
the sender address, app password, mode and demo redirect come from Langflow Global Variables.

Design choices:
- It never raises to the agent. Every outcome is a single line of text, so the agent can report it
  honestly:
  - ``EMAIL_ACCEPTED:`` Gmail's SMTP server accepted the message.
  - ``EMAIL_FAILED:`` it definitely was not sent (bad input, sign-in failure, or Gmail rejected it).
  - ``EMAIL_UNCERTAIN:`` the connection was lost while sending, after Gmail may have received the
    whole message. Retrying could send a duplicate, so it says to check the Sent folder first.
- SMTP acceptance is not inbox delivery, so a success says "accepted", never "delivered".
- Demo mode (the default) redirects every email to ``DEMO_REDIRECT_TO`` and puts the intended
  recipient in the subject. The sample customers use ``@example.com``, which never receives mail.
  If demo mode is on and no redirect is set, it stops before opening any connection.
- The app password is never echoed in results or logs.
"""

from __future__ import annotations

import re
import smtplib
import socket
import ssl
from email.message import EmailMessage
from email.utils import formataddr

from lfx.custom.custom_component.component import Component
from lfx.io import MessageTextInput, MultilineInput, Output, SecretStrInput
from lfx.schema.message import Message

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 465
SMTP_TIMEOUT_SECONDS = 15

ACCEPTED = "EMAIL_ACCEPTED"
FAILED = "EMAIL_FAILED"
UNCERTAIN = "EMAIL_UNCERTAIN"

# Deliberately simple: one address, no display name, no whitespace or header-breaking characters.
_ADDRESS_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")


def _is_valid_address(address: str) -> bool:
    return bool(_ADDRESS_RE.fullmatch(address or ""))


def _redact(text: str, secret: str) -> str:
    # Gmail app passwords are 16 characters. Skipping very short values keeps a misconfigured
    # one-letter password from masking parts of ordinary words.
    return text.replace(secret, "***") if len(secret) >= 8 else text


def _failed(reason: str, secret: str = "") -> str:
    return f"{FAILED}: {_redact(reason, secret)}; nothing was sent"


def _uncertain(to: str, subject: str, reason: str, secret: str = "") -> str:
    reason = _redact(reason, secret)
    return (
        f"{UNCERTAIN}: the connection to {SMTP_HOST} was lost while sending ({reason}), so Gmail may have "
        f'accepted the message for {to} subject="{subject}" or not; do not resend automatically, check '
        f"the sender's Gmail Sent folder first"
    )


def _close_quietly(smtp) -> None:
    if smtp is None:
        return
    try:
        smtp.quit()
    except (smtplib.SMTPException, OSError):
        pass
    finally:
        try:
            smtp.close()
        except OSError:
            pass


def send_gmail(
    *,
    sender: str,
    app_password: str,
    to: str,
    subject: str,
    body: str,
    mode: str = "demo",
    demo_redirect_to: str = "",
    smtp_factory=smtplib.SMTP_SSL,
) -> str:
    """Send one email through Gmail SMTP and describe the outcome in one line. Never raises."""
    sender = (sender or "").strip()
    app_password = (app_password or "").replace(" ", "")  # Google shows app passwords in groups of 4
    to = (to or "").strip()
    subject = (subject or "").strip()
    body = (body or "").strip()
    mode = (mode or "demo").strip().lower()
    demo_redirect_to = (demo_redirect_to or "").strip()

    if mode not in {"demo", "live"}:
        return _failed(f"EMAIL_MODE must be 'demo' or 'live', not {mode!r}")
    if not _is_valid_address(to):
        return _failed(f"invalid recipient address {to!r}")
    if not subject:
        return _failed("the subject is empty")
    if "\n" in subject or "\r" in subject:
        return _failed("the subject must be a single line")
    if not body:
        return _failed("the body is empty")
    if mode == "demo" and not demo_redirect_to:
        return _failed("demo mode needs DEMO_REDIRECT_TO")
    if mode == "demo" and not _is_valid_address(demo_redirect_to):
        return _failed("DEMO_REDIRECT_TO is not a valid email address")
    if not _is_valid_address(sender) or not app_password:
        return _failed("Gmail credentials are not configured (GMAIL_ADDRESS and GMAIL_APP_PASSWORD)")

    if mode == "demo":
        envelope_to = demo_redirect_to
        final_subject = f"[DEMO to {to}] {subject}"
        final_body = (
            f"[Demo mode: this email was meant for {to} and was redirected to the demo inbox.]\n\n{body}"
        )
    else:
        envelope_to = to
        final_subject = subject
        final_body = body

    msg = EmailMessage()
    msg["From"] = formataddr(("Support Team", sender))
    msg["To"] = envelope_to
    msg["Subject"] = final_subject
    if mode == "demo":
        msg["X-Intended-Recipient"] = to
    msg.set_content(final_body)

    # Verify Gmail's certificate and hostname. smtplib's default context verifies neither, which
    # would let an interceptor capture the app password.
    tls_context = ssl.create_default_context()
    smtp = None
    try:
        # Phase 1: connect and sign in. Nothing has been handed to Gmail yet, so any failure here
        # means nothing was sent.
        try:
            smtp = smtp_factory(SMTP_HOST, SMTP_PORT, timeout=SMTP_TIMEOUT_SECONDS, context=tls_context)
            smtp.login(sender, app_password)
        except ssl.SSLCertVerificationError:
            return _failed(f"could not verify the TLS certificate of {SMTP_HOST}")
        except ssl.SSLError as e:
            return _failed(f"TLS error with {SMTP_HOST}: {e.reason or type(e).__name__}")
        except smtplib.SMTPAuthenticationError:
            return _failed("Gmail rejected the sign-in; check GMAIL_ADDRESS and GMAIL_APP_PASSWORD")
        except smtplib.SMTPServerDisconnected:
            # Gmail sometimes drops the connection instead of answering 535 to a wrong app password.
            return _failed(
                "Gmail closed the connection during sign-in; check GMAIL_ADDRESS and GMAIL_APP_PASSWORD, "
                "then try again"
            )
        except (TimeoutError, socket.timeout):
            return _failed(f"timed out connecting to {SMTP_HOST}; try again later")
        except smtplib.SMTPException as e:
            return _failed(f"Gmail SMTP error: {type(e).__name__}: {e}", app_password)
        except OSError as e:
            return _failed(f"could not connect to {SMTP_HOST}: {e}", app_password)

        # Phase 2: send. A reply with an error code is a definite rejection. A lost connection or a
        # timeout may come after Gmail received the whole message, so acceptance is unknown and a
        # retry could send a duplicate.
        try:
            refused = smtp.send_message(msg, from_addr=sender, to_addrs=[envelope_to])
        except smtplib.SMTPRecipientsRefused:
            return _failed(f"Gmail refused the recipient {envelope_to}")
        except smtplib.SMTPSenderRefused:
            return _failed(f"Gmail refused the sender {sender}")
        except smtplib.SMTPResponseException as e:
            reply = e.smtp_error.decode(errors="replace") if isinstance(e.smtp_error, bytes) else str(e.smtp_error)
            return _failed(f"Gmail rejected the message ({e.smtp_code} {reply})", app_password)
        except (smtplib.SMTPException, OSError) as e:
            return _uncertain(to, subject, f"{type(e).__name__}: {e}".rstrip(": "), app_password)
    finally:
        # A failed QUIT after Gmail accepted the message must not change the outcome.
        _close_quietly(smtp)

    if refused:
        return _failed(f"Gmail refused the recipient {envelope_to}")

    redirect_note = " (redirected to the demo inbox)" if mode == "demo" else ""
    return (
        f"{ACCEPTED}: Gmail's SMTP server accepted the message for {to}{redirect_note} "
        f'subject="{subject}"; inbox delivery is not confirmed'
    )


class GmailSenderComponent(Component):
    display_name = "Gmail Sender"
    description = (
        "Sends one email to a customer through Gmail. Returns EMAIL_ACCEPTED when Gmail's SMTP server "
        "accepted the message, EMAIL_FAILED with the reason when it was not sent, or EMAIL_UNCERTAIN when "
        "the connection was lost mid-send (never resend automatically then). Use only for an approved draft "
        "or an explicit send request."
    )
    documentation = "https://github.com/keronell/jeen-ai-assignment_part2"
    icon = "mail"
    name = "GmailSender"

    inputs = [
        MessageTextInput(
            name="to",
            display_name="To",
            info="Recipient email address (the customer's address from the database).",
            tool_mode=True,
            required=True,
        ),
        MessageTextInput(
            name="subject",
            display_name="Subject",
            info="One-line subject.",
            tool_mode=True,
            required=True,
        ),
        MultilineInput(
            name="body",
            display_name="Body",
            info="Plain-text email body.",
            tool_mode=True,
            required=True,
        ),
        MessageTextInput(
            name="sender",
            display_name="Gmail Address",
            info="The Gmail account that sends the email. Use the GMAIL_ADDRESS Global Variable.",
            value="GMAIL_ADDRESS",
            load_from_db=True,
            required=True,
        ),
        SecretStrInput(
            name="app_password",
            display_name="Gmail App Password",
            info="A Google app password (needs 2-Step Verification). Use the GMAIL_APP_PASSWORD Global Variable.",
            value="GMAIL_APP_PASSWORD",
            load_from_db=True,
            required=True,
        ),
        MessageTextInput(
            name="mode",
            display_name="Email Mode",
            info=(
                "demo (default): every email goes to the demo inbox, intended recipient in the subject. "
                "live: the real recipient. Use the EMAIL_MODE Global Variable."
            ),
            value="EMAIL_MODE",
            load_from_db=True,
            advanced=True,
        ),
        MessageTextInput(
            name="demo_redirect_to",
            display_name="Demo Redirect To",
            info="Inbox that receives every email in demo mode. Use the DEMO_REDIRECT_TO Global Variable.",
            value="DEMO_REDIRECT_TO",
            load_from_db=True,
            advanced=True,
        ),
    ]

    outputs = [
        Output(display_name="Send Result", name="send_result", method="send_email"),
    ]

    def send_email(self) -> Message:
        result = send_gmail(
            sender=self.sender,
            app_password=self.app_password,
            to=self.to,
            subject=self.subject,
            body=self.body,
            mode=self.mode,
            demo_redirect_to=self.demo_redirect_to,
        )
        self.status = result
        return Message(text=result)
