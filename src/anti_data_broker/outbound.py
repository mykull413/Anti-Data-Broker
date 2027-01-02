"""Sending through your own mailbox: drafts on disk, and SMTP with an app password that is never saved."""

import contextlib
import email
import email.utils
import os
import re
import smtplib
import ssl
import time
from email.message import EmailMessage

from . import addresses, errors, mailboxes, storage


# You do not need to pay for an email service. A free mailbox sends these letters fine. The servers of the common
# providers are in mailboxes.py; the tool picks them from your address.
SMTP_HELP = ('Sending from here uses your own free mailbox. Create an "app password" in your email account\'s security settings '
             '(the provider needs two-step sign-in turned on first), then run "send" and paste it when asked. It is never saved. '
             'For a provider it does not know, "send" asks for the sending server too (FDB_SMTP_HOST skips that question; add FDB_SMTP_PORT=465 if the server only takes encrypted connections there).')
NO_PASSWORD = 'No app password? Use the send page instead; it needs nothing.'


def or_the_page(words):
    """`words` offer the send page; nothing is said of it while the pages are off."""
    from . import pages  # here, not at the top: it needs the records, which need this
    return pages.say(' ' + words, '')


def saved_servers(profile):
    """The mail servers an app password was tested with in setup, for the address that sends now: {'imap', 'smtp', 'port'},
    or nothing."""
    saved = profile.get('servers') or {}
    return saved if saved.get('for') == str(profile.get('email', '')).strip().lower() else {}


USE_THUNDERBIRD = 'Choose the Mozilla Thunderbird Add-on for this address instead: on the dashboard, in "Your info and Settings", or with the command "mailbox".'


# --- A mail server of your own ---------------------------------------------------------------------------------------
# For the address your letters go out from, these settings come before anything saved: FDB_SMTP_ and FDB_IMAP_, each with
# HOST (or host:port), PORT, SECURITY (ssl or starttls), USER and PASS; and FDB_MAIL_CA_FILE, a certificate to trust.
# They are the original project's names, so settings made for it work here as they are. Always encrypted.

def setting(protocol, name):
    return os.environ.get('FDB_' + protocol + '_' + name, '').strip()


def own_server(protocol):
    """The server you set, as (host, port); each '' when you set none."""
    host = setting(protocol, 'HOST')
    inline = re.fullmatch(r'([^:]+):(\d+)', host)
    return (inline.group(1) if inline else host), setting(protocol, 'PORT') or (inline.group(2) if inline else '')


def own_settings(profile):
    """What setup asked about a mail server of your own, for the address that sends now: any of 'imap_port',
    'imap_security', 'smtp_port', 'smtp_security', 'user' and 'certificate' (its text). Nothing when a server is set
    in the environment: those settings then say it all."""
    return {} if own_server('SMTP')[0] or own_server('IMAP')[0] else saved_servers(profile).get('own') or {}


def security(protocol, own=None):
    """'ssl' (encrypted from the first byte), 'starttls' (upgraded before signing in), or '' when you did not say.
    `own`: what setup saved about the server (see own_settings)."""
    mode = 'ssl' if protocol == 'SMTP' and os.environ.get('FDB_SMTP_SSL') == '1' else setting(protocol, 'SECURITY').lower()
    mode = mode or str((own or {}).get(protocol.lower() + '_security') or '')
    if mode not in ('', 'ssl', 'starttls'):
        raise errors.Oops('FDB_' + protocol + '_SECURITY must be ssl or starttls. Mail without encryption is not supported.')
    return mode


def port_number(protocol, text):
    if not re.fullmatch(r'\d{1,5}', str(text)) or not 1 <= int(text) <= 65535:
        raise errors.Oops('FDB_' + protocol + '_PORT must be a port number between 1 and 65535.')
    return int(text)


def with_certificate(text):
    """What checks a server's identity, trusting the certificate setup saved too."""
    context = ssl.create_default_context()
    if text:
        try:
            context.load_verify_locations(cadata=text)
        except (ssl.SSLError, ValueError) as problem:
            raise errors.Oops('The saved certificate of your mail server cannot be used (' + str(problem)[:100] + '). Set the address up again to give it again.') from None
    return context


def read_certificate(file):
    """A certificate file as text, whichever of the two usual kinds it is (.pem, .crt or .cer)."""
    try:
        with open(os.path.expandvars(os.path.expanduser(file)), 'rb') as opened:
            return certificate_text(opened.read(1024 * 1024))
    except OSError as problem:
        raise errors.Oops('That file cannot be used as a certificate: ' + (problem.strerror or str(problem))[:100] + '.') from None


def certificate_text(data):
    """What a certificate file holds, as text, once it is known to be one and not the server's private key."""
    try:
        if b'PRIVATE KEY' in data:
            raise errors.Oops('That file holds a private key, which belongs on the server only. Give the file with just the certificate.')
        text = data.decode('ascii') if b'-----BEGIN' in data else ssl.DER_cert_to_PEM_cert(data)
        ssl.create_default_context().load_verify_locations(cadata=text)
        return text
    except (OSError, ValueError) as problem:  # SSLError is an OSError
        raise errors.Oops('That file cannot be used as a certificate: ' + (getattr(problem, 'strerror', '') or str(problem))[:100] + '.') from None


def trusted(certificate=''):
    """What checks a server's identity: the certificates this computer trusts, and one of your own if you named it."""
    context, own = with_certificate(certificate), os.environ.get('FDB_MAIL_CA_FILE', '').strip()
    if own:
        try:
            context.load_verify_locations(cafile=os.path.expanduser(own))
        except (OSError, ValueError) as problem:
            raise errors.Oops('The certificate file in FDB_MAIL_CA_FILE cannot be used: ' + own + ' (' + str(problem)[:100] + ').') from None
    return context


def why(problem):
    """A failed connection in words."""
    if isinstance(problem, ssl.SSLCertVerificationError):
        return ('its certificate could not be checked: ' + str(getattr(problem, 'verify_message', '') or problem)[:120].rstrip('.')
                + '. For a mail server of your own, give its certificate file in its settings (or set FDB_MAIL_CA_FILE to it), and use the server name the certificate is for')
    return (str(problem) or type(problem).__name__)[:120]


def listed(profile):
    """What the table of providers says for the address your letters go out from: (reading server, sending server, its port)."""
    imap = (mailboxes.known(addresses.email_domain(profile['email'])) or ('',))[0]
    return (imap, *mailboxes.SENDING.get(imap, ('', None)))


def smtp_host(profile):
    return own_server('SMTP')[0] or saved_servers(profile).get('smtp') or listed(profile)[1]


# Your own provider refusing to send more is not a dead broker address (issue 139). Posteo answers a new account's 51st
# email in an hour with "521 Spamschutz: Der Versand ist auf 50 E-Mails pro Stunde begrenzt" at the recipient, the same
# step at which a server says an address does not exist. A temporary refusal (4xx) or one that speaks of a limit stops the
# run with nothing marked; what went out before it is recorded, and the rest go on the next run.
LIMIT_WORDS = r'limit|begrenzt|quota|\brate\b|too many|exceed|try again later|temporar|throttl'


class SendingLimit(smtplib.SMTPResponseException):
    """The provider refused to send this email now; it says nothing about the broker's address."""


def server_words(text):
    return ' '.join((text.decode('utf-8', 'replace') if isinstance(text, bytes) else str(text)).split())[:300]


def mailbox_full(answer):
    """X.2.2 is a full mailbox at the broker (RFC 3463). Exchange also uses it for your own sending quota."""
    text = server_words(answer[1]) if isinstance(answer, tuple) and len(answer) == 2 else ''
    return bool(re.search(r'\b[45]\.2\.2\b', text)) and not re.search(r'submission|sending|\brate\b', text, re.I)


def sending_limit(answer):
    if mailbox_full(answer):
        return False
    code, text = answer if isinstance(answer, tuple) and len(answer) == 2 else (0, b'')
    text = text.decode('utf-8', 'replace') if isinstance(text, bytes) else str(text)
    return 400 <= (code or 0) < 500 or bool(re.search(LIMIT_WORDS, text, re.I))


def limited(problem):
    """Whether an error from the mail server is the provider's sending limit."""
    if isinstance(problem, smtplib.SMTPRecipientsRefused):
        return bool(problem.recipients) and all(sending_limit(answer) for answer in problem.recipients.values())
    return isinstance(problem, smtplib.SMTPResponseException) and sending_limit((problem.smtp_code, problem.smtp_error))


def check_sign_in(profile):
    """Outlook.com, Hotmail and Live take only Microsoft's own sign-in (Modern Auth, OAuth2), never a password or an app
    password: https://support.microsoft.com/office/d088b986-291d-42b8-9564-9c414e2aa040 (issue 52). Say so before
    asking for a password the mailbox refuses whatever it is."""
    if smtp_host(profile) == mailboxes.SENDING[mailboxes.MICROSOFT[0]][0] and not saved_servers(profile):  # unless setup signed in there with one
        raise errors.Oops('Outlook.com, Hotmail and Live mailboxes take only Microsoft\'s own sign-in, not a password or app password, '
                   'so this tool cannot send or read mail there. ' + (USE_THUNDERBIRD if storage.windows() else 'Use an address that takes an app password, such as a new Gmail account.') + or_the_page('Or use the send page; it needs nothing.'))


def make_email(profile, to, subject, body, cte=None):
    message = EmailMessage()
    message['From'], message['To'], message['Subject'] = profile['email'], to, subject
    message.set_content(body, cte=cte)
    return message


def write_draft(profile, to, subject, body, ref, label):
    # A draft is written as plain text, with none of the quoted-printable "=" line breaks that some mail programs
    # misread, showing "eras=re" for "erasure" (issue 53). Mail the tool sends itself is still encoded for the wire.
    storage.outbox(ref + '-' + label + '.eml').write_bytes(bytes(make_email(profile, to, subject, body, '8bit')))
    return str(storage.outbox(ref + '-' + label + '.eml'))


@contextlib.contextmanager
def signed_out(host, port, own=None):
    """An encrypted connection to a sending server, its identity checked, before signing in."""
    context, mode = trusted((own or {}).get('certificate', '')), security('SMTP', own)
    implicit = mode == 'ssl' or not mode and port == 465  # 465 is encrypted from the first byte (SMTPS); 587 upgrades with STARTTLS
    with (smtplib.SMTP_SSL(host, port, local_hostname='localhost', timeout=60, context=context) if implicit
          else smtplib.SMTP(host, port, local_hostname='localhost', timeout=60)) as server:  # your computer's name is never given; outlook.com also refuses some names
        if not implicit:
            server.starttls(context=context)
        yield server


def test_login(host, port, address, secret, own=None):
    """Sign in to a sending server and leave: nothing is sent. Tries `port`, then the other usual one, or only what
    you set yourself. Returns the port that worked, or raises errors.Oops saying what went wrong."""
    trouble = None
    typed, mode = own_server('SMTP')[1] or (own or {}).get('smtp_port'), security('SMTP', own)
    for each in [port_number('SMTP', typed)] if typed else [465 if mode == 'ssl' else 587] if mode else dict.fromkeys([port or 587, 587, 465]):
        try:
            with signed_out(host, each, *[own] if own else []) as server:
                server.login(address, secret)
            return each
        except smtplib.SMTPAuthenticationError as problem:
            said = problem.smtp_error.decode('utf-8', 'replace') if isinstance(problem.smtp_error, bytes) else str(problem.smtp_error)
            raise errors.Oops('The sending server ' + host + ' refused the app password (' + ' '.join(said.split())[:120] + ').') from None
        except (OSError, smtplib.SMTPException) as problem:
            trouble = trouble or problem
    raise errors.Oops('Could not sign in to the sending server ' + host + ' (' + why(trouble) + ').')


REFUSED_IN_A_ROW = 3  # then it is likely the server refusing you, not one letter


def smtp_send(profile, items, password=None, sent=lambda item, bounced=False, refused='': None):
    """Send through your own mailbox. The password is read from the environment or asked for, and never saved.
    The connection is encrypted and the server's identity is checked before the password is given.
    `sent` is called after each email the server accepts, so a failure half way never causes a second copy,
    with bounced=True for one whose address the server says does not exist, and with the server's words in `refused`
    for one it will not take now (it looks like spam, or the broker's mailbox is full); the rest still go."""
    if not smtp_host(profile):
        raise errors.Oops('This tool does not know the sending server for ' + (addresses.email_domain(profile['email']) or 'your address') + '. Your provider\'s help pages list it (search its name and "SMTP server"). '
                   'Type it when "send" asks, or set FDB_SMTP_HOST to it.' + or_the_page('No server or app password? Use the send page instead; it needs nothing.'))
    check_sign_in(profile)
    own_host, own_port = own_server('SMTP')
    port = port_number('SMTP', own_port or (not own_host and (saved_servers(profile).get('port') if saved_servers(profile).get('smtp') else not security('SMTP') and listed(profile)[2])) or ('465' if security('SMTP') == 'ssl' else '587'))
    host, own = smtp_host(profile), own_settings(profile)
    with signed_out(host, port, own) as server:
        server.login(os.environ.get('FDB_SMTP_USER') or own.get('user') or profile['email'], password or os.environ.get('FDB_SMTP_PASS') or '')
        in_a_row = 0
        for number, item in enumerate(items):
            if number:
                time.sleep(2)  # no need to look like the spammers we are writing to
            message = make_email({**profile, 'email': item.get('sender') or profile['email']}, item['to'], item['subject'], item['body'])
            if message['From'] != profile['email']:
                message['Bcc'] = profile['email']  # sent from a per-broker address: your own copy, since SMTP mail is not filed in Sent
            # A mail app adds these to a draft; sent from here they are ours to add. Without them mail is spam or refused.
            # The Message-ID uses the sender's own domain, so the computer's name is never given.
            message['Date'], message['Message-ID'] = email.utils.formatdate(), email.utils.make_msgid(domain=message['From'].rsplit('@', 1)[-1])
            follows = [ident for ident in item.get('follows') or () if re.fullmatch(r'<[^<>\s]+>', str(ident))]
            if follows:
                message['In-Reply-To'], message['References'] = follows[-1], ' '.join(follows)
            refused, not_now = {}, None
            try:
                refused = server.send_message(message) or {}  # with a Bcc, a dead broker address no longer refuses the whole message
            except smtplib.SMTPRecipientsRefused as problem:
                refused = problem.recipients or {item['to']: None}
            except smtplib.SMTPDataError as problem:  # this letter's text, not the address
                if limited(problem):
                    raise
                not_now = problem.smtp_error
            if mailbox_full(refused.get(item['to'])):
                not_now = refused[item['to']][1]
            if not_now is not None:
                said, in_a_row = server_words(not_now) or 'no reason given', in_a_row + 1
                sent(item, refused=said)
                if in_a_row == REFUSED_IN_A_ROW:
                    raise errors.Oops('Your mail server refused ' + str(in_a_row) + ' letters in a row, the last with "' + said + '". They still wait to be sent, and nothing after them was tried.')
                continue
            in_a_row = 0
            if item['to'] in refused:
                if sending_limit(refused[item['to']]):
                    code, text = refused[item['to']]
                    raise SendingLimit(code, text)
                sent(item, bounced=True)
            else:
                sent(dict(item, message_id=message['Message-ID']))  # a true bounce carries this ID back; see inbound.believed_bounce


def explain(problem):
    if isinstance(problem, smtplib.SMTPAuthenticationError):
        return 'Your email provider refused that password. It wants an app password, not your normal one. ' + SMTP_HELP + or_the_page(NO_PASSWORD) + (' If your provider has no app passwords: ' + USE_THUNDERBIRD if storage.windows() else '')
    if isinstance(problem, ssl.SSLCertVerificationError):
        return 'Your mail server was not signed in to: ' + why(problem) + '.'
    if limited(problem):
        said = problem.smtp_error if isinstance(problem, smtplib.SMTPResponseException) else next(iter(problem.recipients.values()))[1]
        said = server_words(said)
        return ('Your email provider stopped sending: it limits how many emails you may send, and said "' + said + '". That email did not go out, '
                'and nothing after it was tried. A new account is often held to a few dozen an hour and a few hundred a day for its first week. '
                'Wait an hour, or until tomorrow if it speaks of a day, before sending more.')
    return 'That did not work: ' + str(problem)
