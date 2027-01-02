"""Reading replies straight from your own mailbox, read-only, with the same app password as sending."""

import base64
import contextlib
import datetime
import email
import email.policy
import email.utils
import hashlib
import html
import imaplib
import os
import re
import socket
import time
import urllib.parse

from . import addresses, clock, errors, formcheck, keep, mailboxes, outbound, person, records, replies, storage, timings


def reading_server(sending):
    """The reading server that goes with a sending server: smtp.gmail.com reads at imap.gmail.com. The app password goes
    to it, so it must stay with the same company: mail.smtp2go.com must never become mail.imap2go.com, someone else's
    domain. A server it cannot pair is used as it is, as for mail.example.org, which sends and reads at one host."""
    return re.sub(r'^smtp(?=[.-])', 'imap', sending, flags=re.IGNORECASE)  # only a first label that is "smtp" itself


def imap_host(profile):  # the reading server is the sending server's twin: smtp.example.com, imap.example.com
    outbound.check_sign_in(profile)
    host = outbound.own_server('IMAP')[0] or outbound.saved_servers(profile).get('imap')
    listed, _, _ = outbound.listed(profile)
    host = host or ('' if outbound.own_server('SMTP')[0] or outbound.saved_servers(profile).get('smtp') else listed) or reading_server(outbound.smtp_host(profile))
    if not host:
        raise errors.Oops('I do not know your provider\'s mail server. Run "mailbox" with your address to set it up, or paste replies with "reply".')
    return host


MAILBOX_WAIT = 120  # seconds of silence from the mail server before the run gives up


def own_login(address, secret, own=None):
    """The name and password that sign in to read the address your letters go out from: your own settings come first."""
    return outbound.setting('IMAP', 'USER') or outbound.setting('SMTP', 'USER') or (own or {}).get('user') or address, os.environ.get('FDB_IMAP_PASS') or secret


def own_box(connect, host, own=None):
    """The reading server of the address your letters go out from, with the port and encryption you set, if you did."""
    typed = outbound.own_server('IMAP')[1] or (own or {}).get('imap_port')
    port, context = outbound.port_number('IMAP', typed) if typed else 0, outbound.trusted((own or {}).get('certificate', ''))
    return open_box(connect, host, port, outbound.security('IMAP', own), context)


def open_box(connect, host, port, mode, context):
    if mode != 'starttls':
        return connect(host, *[port] if port else [], ssl_context=context)
    box = (imaplib.IMAP4 if connect is imaplib.IMAP4_SSL else connect)(host, port or 143)
    try:  # nothing is signed in to, or read, before the connection is encrypted
        if box.starttls(ssl_context=context)[0] != 'OK':
            raise imaplib.IMAP4.error('the server would not encrypt the connection')
    except BaseException:
        with contextlib.suppress(OSError):  # it is gone already when the certificate was refused, and that is the reason to give
            box.shutdown()
        raise
    return box


def reach(connect, host, watch=None, where='', main=False, own=None):
    """The connection to your mailbox, with a limit on how long the server may stay silent. One run works at a time, so
    a server that never answers must not hold up every run after it. With `watch`, each command is timed for the log.
    `main`: it is the address your letters go out from, which your own mail server settings are for.
    `own`: what setup saved about the server, for any address."""
    if main:
        opened, options = own_box, (connect, host, own)
    else:
        own = own or {}
        opened, options = open_box, (connect, host, own.get('imap_port') or 0, own.get('imap_security', ''), outbound.with_certificate(own.get('certificate', '')))
    before = socket.getdefaulttimeout()
    socket.setdefaulttimeout(MAILBOX_WAIT)  # the connection made now keeps this limit for as long as it lives
    try:
        if watch is None:
            return opened(*options)
        return timings.TimedBox(watch.timed(where + 'connect', opened, *options), watch, where)
    finally:
        socket.setdefaulttimeout(before)


def imap_day(stamp):
    """The day before a moment, as a mail server's search wants it, such as 28-Nov-2026, whatever language the computer
    speaks. A server searches by its own date for a message, in its own timezone (RFC 3501, 6.4.4), so a bounce that came
    minutes after an evening letter can carry an earlier date than the letter's. Starting a day early misses nothing."""
    moment = time.gmtime(stamp - clock.DAY)
    return '%02d-%s-%d' % (moment.tm_mday, 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()[moment.tm_mon - 1], moment.tm_year)


# Mail domains anyone can sign up at: a reply from one says nothing about which broker sent it.
SHARED_MAIL = {'gmail.com', 'googlemail.com', 'yahoo.com', 'outlook.com', 'hotmail.com', 'live.com', 'icloud.com', 'me.com', 'aol.com', 'proton.me', 'protonmail.com', 'gmx.com', 'gmx.net', 'mail.com', 'zoho.com', 'yandex.com'}
CLOSED = ('done', 'no_record', 'refused', 'wont_delete', 'bounced', 'unreachable')


def closed(request):
    """Whether its mail is not looked for. A broker moved to "Refused to Delete" for its silence, or
    for an opt-out alone, may still answer."""
    return request['state'] in CLOSED and not records.silent(request) and not records.only_opted_out(request)

# Providers whose bounces come from a sister domain: Gmail's come from googlemail.com.
SISTER_DOMAINS = ({'gmail.com', 'googlemail.com'}, {'icloud.com', 'me.com', 'mac.com'})
DAEMONS = ('mailer-daemon', 'postmaster')
# What a reply about a submitted form may say and still count without naming the request: a form gives brokers no
# reference they quote back. A demand or a refusal without it is listed for you, as ever.
FORM_KINDS = ('click_link', 'done', 'no_record', 'received', 'turned_away', 'new_message', 'each_email', 'log_in', 'wants_work', 'wants_ad_id')
LEFT_RULES = 16  # counts up when read_left_alone_again learns more
# What mail from the broker's own letter domain may plainly say and count without naming the request: many brokers
# answer from a privacy desk that never quotes the letter. Only when no other open request shares that domain.
# Not "use our form": a company that only handles data for its clients reads much the same, and is not saying that.
LETTER_KINDS = FORM_KINDS
# ...and only mail that is about a privacy request at all: a receipt saying your payment was processed is not.
ABOUT_PRIVACY = r'\b(?:privacy|personal (?:data|information)|data (?:subject|removal|deletion|request)|delet|erasure|opt[- ]?out|do not sell|ccpa|cpra|consumer (?:rights?|request))'


CLOSED_WATCH = 60  # days after a request closed as deleted, or as holding nothing, in which its broker may still need you


def closed_at(request):
    """When a request that is deleted, or holds nothing, closed: their last word on it, or yours; 0 when it is open."""
    if request['state'] not in replies.SETTLED:
        return 0
    said = [r.get('at', 0) for r in request.get('replies') or () if r.get('kind') in replies.SETTLED]
    # What came the day you closed it, you had seen; but after their page said "deleted", a mail to confirm may follow at once.
    days = [keep.day_seconds(line[:10]) + (0 if request.get('by_page') else clock.DAY) for line in request.get('log', [])[-1:]]
    return max([*said, request.get('set_at') or 0]) or max(days, default=0)


def closed_sites(state, sent):
    """The domains of brokers whose request closed lately: {domain: references}. Their mail is opened when its subject is
    about privacy, and counts only when it still needs something from you (see replies.still_needs_you)."""
    found = {}
    for ref, request in sent.items():
        broker = state['brokers'][request['broker']]
        if closed_at(request) > clock.now() - CLOSED_WATCH * clock.DAY and request['broker'] not in state.get('skip', []):
            for domain in {*formcheck.their_domains(broker), addresses.email_domain(broker.get('email'))} - {''}:
                if domain not in SHARED_MAIL and not under_any(domain, formcheck.FORM_HOSTS):
                    found.setdefault(domain, []).append(ref)
    return found


def by_form(request):
    """True for a request that went in through the broker's web form."""
    return request.get('via') == 'form' or any(re.search(r'\bform submitted\b', line, re.I) for line in request.get('log', []))


def last_step(request, text):
    """Whether their mail, after you filled in their page, gives a link to the form that finishes it."""
    return (by_form(request) and request['state'] in ('sent', 'acknowledged', 'verify_email', 'form')
            and bool(re.search(replies.LAST_STEP, ' '.join(str(text).split()), re.I)))


def form_service(sender):
    """True for mail from a privacy-form service many brokers share (OneTrust and the like)."""
    return any(under(addresses.plain_domain(sender), host) for host in formcheck.FORM_HOSTS)


def core_name(name):
    """A broker's name without "Inc." and the like, as words: "Affinity Solutions Inc." -> "affinity solutions"."""
    words = [w for w in re.findall(r'[a-z0-9&]+', str(name).lower()) if w not in person.LEGAL]
    return ' '.join(words)


WEB_ENDING = re.compile(r' (?:com|net|org|io|ai|co)$')
SECOND_RULES = 2  # counts up when mail passed over, and looked at twice already, is worth one more look
SECOND_LOOK = 21  # days back in which a form service's mail, passed over before the rules knew it, is read once more
DESK_WORDS = {'the', 'team', 'privacy', 'data', 'protection', 'office', 'support', 'rights', 'requests', 'request', 'compliance', 'legal', 'from', 'at', 'noreply', 'reply', 'no'}


def names_it(name, full, writer):
    """Whether mail names this broker. One listed under its web address ("El Toro.com, LLC") signs as "El Toro": its name
    without the ending counts too. When only one word is left ("Information.com"), which any mail may use, the mail must
    be signed with just that ("Information Privacy Team") or carry the web address."""
    says = lambda words: bool(re.search(r'(?<![a-z0-9])' + re.escape(words) + r'(?![a-z0-9])', full))
    if len(name) >= 4 and says(name):
        return True
    if ' ' in name and len(name) >= 12 and says(re.sub(r'[ &]', '', name)):  # "Acme Digital Media" writing as "Acmedigitalmedia"
        return True
    short = WEB_ENDING.sub('', name)
    if short == name:
        return False
    return says(name.replace(' ', '.')) or (says(short) if ' ' in short else [w for w in core_name(writer).split() if w not in DESK_WORDS] == [short])


def squeezed(name, legal=True):
    """A name as one word, as some services write it: "U.S. Acme Corporation" -> "usacmecorporation"."""
    return re.sub(r'[^a-z0-9]', '', str(name).lower() if legal else core_name(name))


# The line a form service puts under each mail names the company whose form you filled in; the signature may be the desk of its sister.
SENT_FROM = r'\bthis e-?mail was sent (?:from|by|on behalf of) ([^.!?;|]{3,80})'


def told_apart(state, sent, found, subject, writer, full):
    """Of several requests whose brokers a mail names: the one whose form it says it was sent from, or else the one named in its
    subject or signature, or else the one named in full, "Inc." and all. A short name ("Field Partners") is often only a phrase, or a company whose pixel is in the mail."""
    names = {ref: str(state['brokers'][sent[ref]['broker']]['name']) for ref in found}
    head = (str(subject) + ' ' + str(writer)).lower()
    foot = ' '.join(re.findall(SENT_FROM, ' '.join(re.sub(r'<[^>]*>', ' ', full).split())))
    for told in ({ref for ref, name in names.items() if foot and names_it(core_name(name), foot, '')},
                 {ref for ref, name in names.items() if names_it(core_name(name), head, writer)},
                 {ref for ref, name in names.items() if squeezed(name) != squeezed(name, legal=False) and re.search(r'(?<![a-z0-9])' + r'[^a-z0-9]{1,3}'.join(map(re.escape, re.findall(r'[a-z0-9]+', name.lower()))) + r'(?![a-z0-9])', full)}):
        if len(told) == 1:
            return told.pop()
    return ''


def names_their_site(broker, written):
    """Whether what a mail says or links to carries the broker's own domain ("questions? see acme.example")."""
    theirs = {d for d in formcheck.their_domains(broker) if d not in SHARED_MAIL and not under_any(d, formcheck.FORM_HOSTS)}
    return any(re.search(r'(?<![a-z0-9-])' + re.escape(d) + r'(?![a-z0-9-]|\.[a-z0-9])', written) for d in theirs)


def signed_as_site(broker, writer):
    """Whether mail is signed with the name in the broker's own web address: "Acme Davis' Privacy Team" for acmedavis.com."""
    signed = ''.join(w for w in core_name(re.sub(r"['’]s?(?= |$)", '', writer)).split() if w not in DESK_WORDS | {'on', 'behalf', 'of', 'gdpr', 'ccpa'})
    return len(signed) >= 6 and any(company_name(d) == signed for d in formcheck.their_domains(broker) if d not in SHARED_MAIL)


def one_of_a_group(state, sent, found):
    """Of several requests to companies of one group that share a web address: the first that has not been answered, so each
    of the group's mails goes to one of them. '' when they are not one group."""
    if len(found) < 2 or not set.intersection(*(formcheck.their_domains(state['brokers'][sent[ref]['broker']]) for ref in found)) - SHARED_MAIL - set(formcheck.FORM_HOSTS):
        return ''
    waiting = [ref for ref in sorted(found) if sent[ref]['state'] == 'sent']
    return waiting[0] if waiting else ''


def signed_short(name, writer, sites=()):
    """Whether mail is signed with the first words of this broker's name alone: "Acme-Privacy" for "Acme Brand Solutions".
    Three letters are enough when they are its web address too ("Privacy Team at ABC", abc.com)."""
    words = [w for w in core_name(writer).split() if w not in DESK_WORDS]
    return (len(' '.join(words)) >= 4 or len(words) == 1 and len(words[0]) == 3 and words[0] in {company_name(d, whole=True) for d in sites}) and name.split()[:len(words)] == words


def fresh_forms(state, sent):
    """The open requests whose form you sent, or opened from the dashboard, in the last three days: a mail asking you to
    confirm it may come from any company that runs the form for them."""
    opened, oldest, out = state.get('form_opened') or {}, clock.now() - FORM_FRESH, {}
    for ref, request in sent.items():
        went = [keep.day_seconds(line[:10]) for line in request.get('log', []) if re.search(r'\bform submitted\b', line, re.I)]
        if not closed(request) and (went and (went[-1] or 0) >= oldest - clock.DAY or opened.get('ref') == ref and opened.get('at', 0) >= oldest):
            out[ref] = request
    return out


# The subject of a mail that asks about a request you just made, whoever sent it.
FORM_SUBJECT = re.compile(r'verif|confirm|validat|passcode|\bcode\b|\b(?:privacy|data|dsar|dsr|consumer|deletion|delete|removal|opt[- ]?out|your|rights) (?:\w+ )?request|\brequest (?:id|received|submitted)', re.IGNORECASE)


def named_request(state, sent, full, writer='', written='', subject=''):
    """The one open request whose broker this mail names, or ''. Mail from a shared form service names its client.
    `writer` is the name it is signed with ("The El Toro Privacy Team"), `written` what it says, without its headers: when
    no broker is named in full, their own web address there counts, or a form just sent and the first words of the name."""
    found, open_refs = set(), [ref for ref, request in sent.items() if not closed(request)]
    for ref in open_refs:
        name = core_name((state['brokers'].get(sent[ref]['broker']) or {}).get('name', ''))
        whole = squeezed((state['brokers'].get(sent[ref]['broker']) or {}).get('name', ''))
        if names_it(name, full, writer) or len(whole) >= 12 and re.search(r'(?<![a-z0-9])' + whole + r'(?![a-z0-9])', full):
            found.add(ref)
    if not found:
        found = {ref for ref in open_refs if names_their_site(state['brokers'][sent[ref]['broker']], written)}
    if not found:
        found = {ref for ref in open_refs if signed_as_site(state['brokers'][sent[ref]['broker']], writer)}
    if not found:
        found = {ref for ref in open_refs if by_form(sent[ref]) and any(signed_by_sister(name, writer, subject) for name in sister_names(state, sent[ref]))}
    if not found:
        found = {ref for ref in fresh_forms(state, sent) if signed_short(core_name(state['brokers'][sent[ref]['broker']]['name']), writer, formcheck.their_domains(state['brokers'][sent[ref]['broker']]))}
    # One company listed twice under two names (two state registries), both sent to one form: the mail names
    # only one of them, yet may be about either.
    named = set(found)
    forms = {formcheck.request_form(state, sent[ref]) for ref in found} - {''}
    found |= {ref for ref in open_refs if formcheck.request_form(state, sent[ref]) in forms}
    if len(found) == 1:
        return found.pop()
    told = told_apart(state, sent, named, subject, writer, full) if len(named) > 1 else ''
    if told:
        return told
    return form_just_used(state, sent, found) or (named.pop() if len(named) == 1 else one_of_a_group(state, sent, named))


def sister_names(state, request):
    """The other names a broker goes by, as its own answers to your letter show: "kinfolk" when acme.example answered from kinfolk.example."""
    own, found = formcheck.their_domains(state['brokers'][request['broker']]), set()
    for saved in request.get('replies') or ():
        domain = formcheck.registered_domain(addresses.plain_domain(addresses.sender(saved.get('from'))))
        if saved.get('how') in ('subject', 'replied') and domain and domain not in own | SHARED_MAIL and not under_any(domain, (*formcheck.FORM_HOSTS, *formcheck.HELPDESKS)):
            found.add(company_name(domain))
    return {name for name in found if len(name) >= 3 and name not in DESK_WORDS}


def signed_by_sister(name, writer, subject):
    """Whether a form service's mail is signed with that name, or is about a request to it ("Please confirm your request to Kinfolk")."""
    return ([w for w in core_name(writer).split() if w not in DESK_WORDS] == [name]
            or bool(re.search(r'\b(?:requests? (?:to|with|at)|from|on behalf of) (?:the )?' + re.escape(name) + r'(?![\w-]|\.\w)', str(subject), re.I)))


def whose_number(state, sent, text):
    """The request a mail names by the broker's own number for it, open or closed, or ''. Two companies may share one form and one
    desk: the number tells their mail apart. Where both noted it, it belongs to the one that had it first. The start of an address
    of yours, once noted as such a number, is none: it is in mail from everyone."""
    found, mine = {}, {address.split('@')[0].lower() for address in mailboxes.own_addresses(state)}
    for ref, request in sent.items():
        for line in request.get('log', []):
            noted = re.match(r'(\d{4}-\d\d-\d\d)\s+Their reference: (\S+)\.$', line)
            if noted and noted[2].lower() not in mine and len(noted[2]) >= 8 and re.search(r'\d', noted[2]) and re.search(r'[a-z]', noted[2], re.I) and re.search(r'(?<![\w-])' + re.escape(noted[2]) + r'(?![\w-])', text, re.I):
                found[ref] = min(noted[1], found.get(ref, noted[1]))
    first = [ref for ref, day in found.items() if day == min(found.values())]
    return first[0] if len(first) == 1 else ''


FORM_FRESH = 3 * clock.DAY


def form_just_used(state, sent, found):
    """Of several requests a form service's mail may be about: the one whose form you opened from the dashboard in the
    last three days, else the one alone still waiting on its form. '' when that does not settle it."""
    opened = state.get('form_opened') or {}
    if opened.get('ref') in found and clock.now() - opened.get('at', 0) <= FORM_FRESH:
        return opened['ref']
    waiting = [ref for ref in found if sent[ref]['state'] == 'form']
    return waiting[0] if len(waiting) == 1 else ''


def company_name(domain, whole=False):
    """The company's own part of a domain: broker.tv -> broker, broker.co.uk -> broker. '' when there is none.
    `whole`: only when the domain is just that name and its ending (privacy.broker.com has more in front)."""
    parts = str(domain or '').lower().split('.')
    ending = 2 if len(parts) > 2 and len(parts[-1]) == 2 and parts[-2] in ('co', 'com', 'org', 'net', 'ac', 'gov') else 1
    if len(parts) < ending + 1 or whole and len(parts) != ending + 1:
        return ''
    return parts[-ending - 1]


def helpdesk_names(domain):
    """The help-desk addresses a company with this mail domain may answer from: broker.tv -> broker.zendesk.com, ..."""
    name = company_name(domain)
    return ['%s.%s' % (name, desk) for desk in formcheck.HELPDESKS] if len(name) >= 4 and domain not in SHARED_MAIL else []


def sister_domain(sender_domain, home):
    """The same company under another ending: broker.com for broker.tv, nothing in front of either. Only ever believed
    with your reference in the subject, which only a reply to your letter carries."""
    name = company_name(home, whole=True)
    return bool(sender_domain and home and sender_domain != home and len(name) >= 5 and home not in SHARED_MAIL
                and sender_domain not in SHARED_MAIL and company_name(sender_domain, whole=True) == name)


def under(domain, base):
    return bool(domain and base) and (domain == base or domain.endswith('.' + base))


def provider_domains(profile):
    """The domains your own mail provider writes from: your addresses', your sending and reading servers' (mail.example.org
    is example.org's), and their sister domains."""
    found = {addresses.email_domain(address) for address in person.own_emails(profile)}
    for host in (outbound.smtp_host(profile), outbound.own_server('IMAP')[0], outbound.saved_servers(profile).get('imap')):
        labels = str(host or '').strip().strip('.').lower().split('.')
        if len(labels) >= 2:
            found.add('.'.join(labels[1:] if len(labels) >= 3 else labels))
    for group in SISTER_DOMAINS:
        if found & group:
            found |= group
    return {domain for domain in found if domain}


def carries_sent_id(request, full):
    """Whether a mail quotes the ID one of the request's letters went out with."""
    return any(ident.strip('<> ').lower() in full for ident in request.get('sent_ids') or () if ident.strip('<> '))


def fails_sender_checks(message):
    """Whether your mail provider found that a mail does not come from the domain it names. A provider writes what its
    checks found (SPF, DKIM, DMARC) at the top of each mail it takes in; only that top line is its own, a sender can add
    lines below it. No such line, or one that fails nothing, leaves the mail as it was read before."""
    lines = message.get_all('Authentication-Results') or []
    top = ' '.join(str(lines[0]).lower().split()) if lines else ''
    return bool(re.search(r'\bdmarc=fail\b', top) or re.search(r'\bspf=(?:fail|softfail)\b', top) and not re.search(r'\bdkim=pass\b', top))


def sends_to_own_form(request, broker, message, kind):
    """Whether mail that failed the sender checks can still be believed when it says to use the broker's form. Their mailing
    list rewrites the mail and breaks the check. It must name the broker's own domain as its sender, answer the very ID your
    letter went out with, which only those it reached know, and link to the broker's own site: nothing is closed by it."""
    answered = ' '.join(str(message[k] or '') for k in ('In-Reply-To', 'References')).lower()
    own = [d for d in formcheck.their_domains(broker) if d not in SHARED_MAIL]
    hosts = [urllib.parse.urlsplit(link).hostname or '' for link, _ in links_in(message)]
    return (kind == 'use_form' and any(under(addresses.plain_domain(addresses.sender(message['From'])), d) for d in own)
            and carries_sent_id(request, answered) and any(under(host, d) for host in hosts for d in own))


def believed_bounce(profile, request, broker, sender, full, forged=False):
    """Whether a bounce can be acted on. Anyone can write "mailer-daemon" in front of their own domain, so that alone
    proves nothing. It is believed when it carries the ID one of the request's letters went out with, which only your
    provider, the broker's mail server and the broker ever saw; or when it comes from your own provider's mail server,
    or from the broker's own domain. A letter sent from your mail app has no ID on record, so those two still count."""
    if carries_sent_id(request, full):
        return True
    if forged:  # the name in front of it is all the other two go by
        return False
    domain, home = addresses.plain_domain(sender), addresses.email_domain(broker.get('email'))
    if sender.split('@')[0] in DAEMONS and any(under(domain, own) for own in provider_domains(profile)):
        return True
    return home not in SHARED_MAIL and under(domain, home)


def unreadable(state, sent, seen, ref, raw, problem):
    """One message the reader cannot take apart, such as one in a character set nobody knows. It is listed once, and
    the rest are still read: one odd message, or one made to trip the reader, must not stop every run after it."""
    try:
        ident = (email.message_from_bytes(raw, policy=email.policy.default)['Message-ID'] or '').strip()
    except Exception:
        ident = ''
    ident = ident or 'sha256:' + hashlib.sha256(raw).hexdigest()
    ref = ref or next((r for r in re.findall(r'req-[0-9a-f]{8}', raw.decode('utf-8', 'replace').lower()) if r in sent), '')
    if ident in seen:
        return None
    seen.add(ident)
    if not ref or left_alone(state, sent[ref]['broker'], ident):
        return None
    return {'ref': ref, 'broker': state['brokers'][sent[ref]['broker']]['name'], 'kind': 'unreadable', 'answer': None,
            'meaning': 'Mail about this request came in that I could not read to the end (' + (str(problem) or type(problem).__name__)[:120] + '), '
                       'so check it yourself: open it in your mail app, and if it answers your request, paste it with "reply".'}


def yours(profile, mine, sender):
    """Mail you sent: from one of your addresses, or your own copy of a letter sent from a per-broker address."""
    return sender in mine or bool(profile.get('alias_domain')) and sender.endswith('@' + profile['alias_domain'])


# Mail whose text is web-page markup, even in a part that says it is plain text (some privacy desks send it that way).
MARKUP = re.compile(r'<(?:br|p|div|table|td|span|html|body)\b[^<>]*>', re.I)


def html_text(body):
    """The words of an HTML mail: no style sheet, script or head (a privacy service's mail opens with a page of style
    rules, which buried the company it writes for), a line break where the page breaks a line, and entities decoded."""
    body = re.sub(r'(?is)<(style|script|head|title)\b.*?</\1\s*>|<!--.*?-->', ' ', str(body))
    body = re.sub(r'(?i)<br\s*/?>|</(?:p|div|tr|li|h[1-6]|table)>', chr(10), body)
    return html.unescape(re.sub(r'<[^<>]+>', ' ', body))


def links_in(message):
    """(address, words on it) for every https link in a message: from the HTML's <a href> and from plain text."""
    found = []
    for piece in message.walk():
        if piece.get_content_maintype() != 'text':
            continue
        try:
            content = str(piece.get_content())
        except Exception:
            continue
        if piece.get_content_subtype() == 'html':
            for href, words in re.findall(r'<a\b[^>]*?href\s*=\s*["\']([^"\']+)["\'][^>]*>(.*?)</a>', content, re.I | re.S):
                found.append((html.unescape(href).strip(), ' '.join(html.unescape(re.sub(r'<[^<>]+>', ' ', words)).split())[:120]))
        else:
            found += [(url.rstrip('.,;:)]>\''), '') for url in re.findall(r'https://[^\s<>"]+', content)]
    return [(url, words) for url, words in found if url.lower().startswith('https://')]


HELD = 1000  # set-aside messages looked at again each run, at most


def broker_of_sender(state, sender):
    """The one broker you wrote to whose own domains (its letter address, its help desk, its websites, a domain you said
    is theirs) the sender's domain is under, or ''. A free mail domain names nobody."""
    domain = addresses.plain_domain(sender)
    if not domain or domain in SHARED_MAIL:
        return ''
    found = set()
    for request in state['requests'].values():
        if not request.get('sent_at'):
            continue
        key, broker = request['broker'], state['brokers'].get(request['broker']) or {}
        home = addresses.email_domain(broker.get('email'))
        theirs = {home} | set(helpdesk_names(home)) | set(formcheck.their_domains(broker)) | set((state.get('also_from') or {}).get(key, ()))
        if any(d and '@' not in d and d not in SHARED_MAIL and under(domain, d) for d in theirs):
            found.add(key)
    return found.pop() if len(found) == 1 else ''


def saved_text(data):
    """What a saved email file holds, as (sender, subject, text, Message-ID, links). It may be the raw source (Yahoo's
    "View raw message", saved), that page saved as HTML, or just the email's text copied into a file."""
    data = data[:READ_FILE_LIMIT]
    if re.match(rb'\s*<', data) and re.search(rb'<pre', data[:200000], re.I):  # the raw-source page saved as a web page
        inner = re.search(rb'<pre[^>]*>(.*?)</pre>', data, re.I | re.S)
        data = html.unescape(inner.group(1).decode('utf-8', 'replace')).encode('utf-8') if inner else data
    message = email.message_from_bytes(data.lstrip(), policy=email.policy.default)
    try:
        headed = bool(message['From']) and (message['Subject'] is not None or bool(message['Date']))
    except Exception:
        headed = False
    if not headed:
        return '', '', data.decode('utf-8', 'replace'), '', None
    part = message.get_body(('plain', 'html'))
    try:
        body = part.get_content() if part else ''
    except Exception:
        body = ''
    if part is not None and part.get_content_subtype() == 'html' or MARKUP.search(body):
        body = html_text(body)
    return addresses.sender(message['From']), addresses.printable(message['Subject'] or ''), str(message['Subject'] or '') + chr(10) + body, (message['Message-ID'] or '').strip(), links_in(message)


READ_FILE_LIMIT = 5 * 1024 * 1024


def under_any(domain, parents):
    return bool(domain) and any(under(domain, parent) for parent in parents)


def form_service_ref(state, text, links):
    """Mail from a privacy-form service (OneTrust and the like) writes for many companies. It is placed when its links go
    to exactly one broker you wrote to (its own website, not the service's), or else its text names exactly one."""
    keys = {broker_of_sender(state, 'x@' + host) for host in (re.sub(r'^https?://([^/:?#]+).*$', r'\1', link, flags=re.I).lower() for link, _ in links or ())} - {''}
    if len(keys) == 1:
        key = keys.pop()
        mine = sorted((r for r in state['requests'].values() if r['broker'] == key and r.get('sent_at')), key=lambda r: r['sent_at'])
        return mine[-1]['ref'] if mine else ''
    maybe = replies.maybe_refs(state, text, 2) if not keys else []
    return maybe[0] if len(maybe) == 1 else ''


def read_saved_mail(state, data, name=''):
    """An email you saved as a file from a mailbox the tool cannot read. You handed it over, as you would paste it, so it
    is read for the request it names: the reference in it or in the file's name, else the one broker whose own domain it
    came from. Otherwise it is listed and nothing changes: put the request's reference at the start of the file's name."""
    profile = person.need_profile(state)
    sender, subject, text, ident, links = saved_text(data)
    seen = set(state.get('read', []))
    ident = ident or 'sha256:' + hashlib.sha256(' '.join(text.split()).encode('utf-8')).hexdigest()
    label = subject or name or 'A saved email'
    if ident in seen:
        return {'ref': '', 'broker': label, 'kind': 'already', 'answer': None, 'meaning': 'Already read before; nothing changed.'}
    if sender and yours(profile, {a.lower() for a in person.own_emails(profile)}, sender):
        return {'ref': '', 'broker': label, 'kind': 'yours', 'answer': None, 'meaning': 'This is an email you sent, not a broker\'s reply; nothing changed.'}
    ref = replies.find_ref(state, name) or replies.find_ref(state, text)
    if not ref and sender:
        key = broker_of_sender(state, sender)
        mine = sorted((r for r in state['requests'].values() if r['broker'] == key and r.get('sent_at')), key=lambda r: r['sent_at'])
        ref = mine[-1]['ref'] if key and mine else ''
    if not ref and sender and under_any(addresses.plain_domain(sender), formcheck.FORM_HOSTS):
        ref = form_service_ref(state, text, links)
    if not ref:
        maybe = replies.maybe_refs(state, text, 3)
        return {'ref': '', 'broker': label, 'kind': 'unmatched', 'answer': None,
                'meaning': 'It does not say which request it answers' + (' (it may be ' + ', or '.join(replies.about(state, r) for r in maybe) + ')' if maybe else '') +
                           '. Put the request\'s reference at the start of the file\'s name, such as "req-1a2b3c4d yahoo.txt", and read the saved emails again.'}
    found = replies.read_reply(state, ref, text, links=links)
    state['read'] = sorted(seen | {ident})
    keep.keep(state, ref, data if isinstance(data, bytes) else str(data).encode('utf-8'), ident=ident, kind=found.get('kind', ''), how='saved file')
    return found


def answer_stranger(state, key, theirs):
    """You read a reply from a sender the tool did not know. Theirs: mail from that domain (or, at a free mail service,
    that address) counts as the broker's from now on, and the next inbox check acts on this one. Not theirs: it is
    never looked at again."""
    entry = next((s for s in state.get('strangers', []) if s['key'] == str(key).strip().lower()), None)
    if entry is None:
        raise errors.Oops('That email is no longer waiting for an answer: reload the dashboard.')
    request = state['requests'].get(entry['ref'])
    state['strangers'].remove(entry)
    if not theirs:
        state['held'] = [i for i in state.get('held', []) if i != entry['ident']]
        state['read'] = sorted(set(state.get('read', [])) | {entry['ident']})
        return 'Set aside: that email is not looked at again.'
    domain = addresses.plain_domain(entry['sender'])
    if request is None or not domain:
        raise errors.Oops('That email has no sender or request on record any more; paste it with "reply" instead.')
    said = entry['sender'] if domain in SHARED_MAIL or form_service(entry['sender']) else domain  # a form service writes for many brokers
    also = state.setdefault('also_from', {}).setdefault(request['broker'], [])
    if said not in also:
        also.append(said)
    records.log(request, 'You said mail from ' + said + ' is theirs.')
    now, name = 'Mail from ' + said + ' now counts as ' + state['brokers'][request['broker']]['name'] + '\'s. ', state['brokers'][request['broker']]['name']
    before, found = request['state'], read_saved_copy(state, entry)
    if not found:
        return now + 'The next inbox check reads this reply.'
    if request['state'] == before and found['kind'] in ('unclear', 'unconfirmed', 'stranger'):
        return now + 'This reply was read again, but the program can\'t tell what it means, so ' + name + '\'s status stays as it is. Read the email yourself: "Manage" on its request has the statuses you can set.'
    return now + 'This reply was read: ' + found['meaning']


def read_saved_copy(state, entry):
    """Read the kept copy of a reply once you said whose it is, with no wait for the next inbox check. None when there is no copy."""
    request, ctx = state['requests'][entry['ref']], reading_context(state)
    saved = next((r for r in request.get('replies') or [] if r['key'] == keep.key(entry['ident'])), None)
    if not saved or entry['ref'] not in ctx['sent']:
        return None
    try:
        raw = keep.path_of(state, entry['ref'], saved['file']).read_bytes()
        found = read_message(state, ctx['profile'], ctx['sent'], ctx['mine'], ctx['seen'], entry['ref'], 'yours' if saved.get('how') == 'desk' else saved.get('how') or 'form', raw)
    except (errors.Oops, OSError, LookupError, ValueError):
        return None
    if found:
        state['read'] = sorted(ctx['seen'] | {entry['ident']})
        state['held'] = [i for i in state.get('held', []) if i != entry['ident']]
        state['strangers'] = [s for s in state.get('strangers', []) if s['ident'] != entry['ident']]
    return found


def link_sender(state, ref, address, undo=False):
    """You found a reply the inbox checks missed: mail from this one address counts as this broker's from now on, and is
    looked for, with or without your reference in it. Mail from it that was listed but not acted on is read again.
    `undo` takes back an address you linked, or a domain you said is theirs; what was read stays as it is."""
    request = state['requests'].get(str(ref or '').strip().lower())
    if not request:
        raise errors.Oops('No request with reference ' + str(ref) + '.')
    key, said = request['broker'], str(address or '').strip().lower()
    name, linked = state['brokers'][key]['name'], state.setdefault('also_from', {})
    if undo:
        if said not in linked.get(key, []):
            raise errors.Oops(said[:80] + ' is not linked to ' + name + '.')
        linked[key].remove(said)
        if not linked[key]:
            del linked[key]
        records.log(request, 'You unlinked ' + said + '.')
        return 'Mail from ' + said + ' no longer counts as ' + name + '\'s. Replies already read stay as they are.'
    if not said or addresses.clean_email(said) != said:
        raise errors.Oops('That is not an email address: ' + said[:60])
    profile = person.need_profile(state)
    if yours(profile, {a.lower() for a in person.own_emails(profile)}, said):
        raise errors.Oops('That is your own address. Type the address the reply came from.')
    if said.split('@')[0] in DAEMONS:
        raise errors.Oops('That address only reports mail that could not be delivered; it is not a broker\'s.')
    if form_service(said):
        raise errors.Oops('That address belongs to a form service many brokers share, so it cannot stand for one of them. Its mail is read already when it names the broker.')
    if not request.get('sent_at') and not records.form_waiting(request) and request['state'] != 'id_wall':
        raise errors.Oops('Nothing has been sent to ' + name + ' yet, so no email can be its answer.')
    owner = broker_of_sender(state, said)
    if owner and owner != key:
        raise errors.Oops('That address is at the domain of ' + state['brokers'][owner]['name'] + ', which you also wrote to, so it cannot stand for ' + name + '.')
    others = sorted(state['brokers'][k]['name'] for k, senders in linked.items() if k != key and said in senders and k in state['brokers'])
    if said not in linked.setdefault(key, []):
        linked[key].append(said)
        records.log(request, 'You linked ' + said + ' to them.')
    again = {item['key'] for r in state['requests'].values() if r['broker'] == key for item in r.get('replies') or ()
             if item.get('from') == said and item.get('kind') in keep.NOT_ACTED_ON}
    if again:
        state['read'] = [ident for ident in state.get('read', []) if keep.key(ident) not in again]
    return ('Mail from ' + said + ' now counts as ' + name + '\'s.'
            + (' It is linked to ' + ', '.join(others) + ' too, so mail from it is matched only when it names the request.' if others else '')
            + (' That request is closed, so its mail is not looked for now.' if closed(request) else ''))


def answers_from(request):
    """When mail from an address you linked can first be an answer: when the letter went; for a form, the day it was put
    on your list, as you may have filled it in well before you said so, or not said so yet."""
    listed = [keep.day_seconds(line[:10]) for line in request.get('log', []) if re.search(r'Form sheet written|written as a form sheet', line)]
    return min([at for at in listed + [request.get('sent_at')] if at], default=clock.now())


def linked_senders(state, sent):
    """The addresses you linked to a broker, and those that answered your letter before: {address: references of its open
    requests}. Looked for wherever they write from, a free mail service too, as it is that one address that is known."""
    found = {}
    for ref, request in sent.items():
        if not closed(request):
            for said in (state.get('also_from') or {}).get(request['broker'], ()):
                if '@' in said:
                    found.setdefault(said, []).append(ref)
    # An address that answered your letter itself before, such as an outside help desk, when it wrote for one broker only.
    wrote = {}
    for ref, request in state['requests'].items():
        for reply in request.get('replies') or ():
            if reply.get('how') == 'replied' and reply.get('from') and not form_service(reply['from']) and reply['from'].split('@')[0] not in DAEMONS:
                wrote.setdefault(reply['from'].lower(), set()).add(ref)
    for said, refs in wrote.items():
        ref = next(iter(refs))
        if len(refs) == 1 and ref in sent and not closed(sent[ref]) and said not in found:
            found[said] = [ref]
    return found


def read_message(state, profile, sent, mine, seen, ref, how, raw, fallback=None, lookup=False):
    """What one downloaded message means for your requests: an item to list, or None for mail that is not about them.
    Mail about a request from a sender it did not recognise is not counted as read: each run looks at it again, so it
    is acted on once the tool knows who wrote it (a newer version, a corrected address). It is listed only the first time."""
    if keep_earlier(state, profile, sent, mine, seen, ref, how, raw, fallback):
        return None
    note = {}
    found = judge_message(state, profile, sent, mine, seen, ref, how, raw, fallback, lookup, note)
    if found and found.get('ref') and note.get('ident'):  # a copy of it, whatever it said, as the outbox keeps letters
        keep.keep(state, found['ref'], raw, ident=note['ident'], kind=found.get('kind', ''), how=how)
    ident, held = note.get('ident'), state.setdefault('held', [])
    if found and ident and how != 'bounce' and found.get('kind') == 'stranger':
        seen.discard(ident)
        if ident in held:
            return None
        held.append(ident)
        del held[:-HELD]
        # Kept for the dashboard, where you say whether it is theirs.
        strangers = state.setdefault('strangers', [])
        strangers.append({'key': hashlib.sha256(ident.encode('utf-8')).hexdigest()[:12], 'ident': ident, 'ref': found['ref'],
                          'sender': found.get('sender', ''), 'subject': found.get('subject', ''), 'at': clock.now()})
        del strangers[:-HELD]
    elif ident in held:
        held.remove(ident)
        state['strangers'] = [s for s in state.get('strangers', []) if s['ident'] != ident]
    return found


def keep_earlier(state, profile, sent, mine, seen, ref, how, raw, fallback):
    """While replies read before copies were kept are fetched again: save a copy of one of them, and do nothing else
    with it, as it was acted on when first read. True when the message was one of those."""
    skip = keep.earlier(state)
    if skip is None:
        return False
    found = identify(state, sent, ref, how, raw, fallback)
    if found['ident'] not in seen:
        return False
    if keep.key(found['ident']) not in skip:
        keep.done_with(state, found['ident'])
        if found['ref'] and not yours(profile, mine, found['sender']):
            text = str(found['message']['Subject'] or '') + '\n' + found['body']
            keep.keep(state, found['ref'], raw, ident=found['ident'], kind='bounced' if found['bounce'] else replies.classify(text, state.get('learned', ())), how=found['how'], earlier=True)
    return True


def sharing(state, sent, sender):
    """The open requests whose letters went to the domain this mail comes from."""
    domain = addresses.plain_domain(sender)
    return [ref for ref, request in sent.items() if not closed(request) and domain and domain not in SHARED_MAIL
            and addresses.email_domain(state['brokers'][request['broker']].get('email')) == domain]


def vouched(state, ref, sender):
    """Whether you said mail from this sender is this broker's."""
    return any(sender == said if '@' in said else under(addresses.plain_domain(sender), said)
               for said in (state.get('also_from') or {}).get(state['requests'][ref]['broker'], ()))


def plainly_about(state, request, words):
    """Whether mail names this request's broker or its website, or repeats the case number they gave it before."""
    broker = state['brokers'][request['broker']]
    earlier = ' '.join(re.sub(r'req-[0-9a-f]{8}', ' ', str(reply.get('subject') or '').lower()) for reply in request.get('replies') or ())
    numbers = {number for number in re.findall(r'[a-z0-9]{5,}', earlier) if re.search(r'\d', number)} | {str(request.get('their_ref') or '').lower()} - {''}
    return names_it(core_name(broker['name']), words, '') or names_their_site(broker, words) or any(
        re.search(r'(?<![a-z0-9])' + re.escape(number) + r'(?![a-z0-9])', words) for number in numbers)


def desks(state, sent):
    """Who else's mail a sender may bring: {address or domain: brokers}, for the senders you said are a broker's and the
    outside addresses that answered a letter, whether that request is still open or not."""
    found = {}
    for key, said in (state.get('also_from') or {}).items():
        for one in said:
            found.setdefault(one, set()).add(key)
    for request in state['requests'].values():
        home = addresses.email_domain((state['brokers'].get(request['broker']) or {}).get('email'))
        for reply in request.get('replies') or ():
            sender = str(reply.get('from') or '').lower()
            if reply.get('how') == 'replied' and sender and addresses.plain_domain(sender) != home and not form_service(sender) and sender.split('@')[0] not in DAEMONS:
                found.setdefault(sender, set()).add(request['broker'])
    for request in sent.values():  # and the broker whose own domain it is
        home = addresses.email_domain((state['brokers'].get(request['broker']) or {}).get('email'))
        for one, brokers in found.items():
            if home and home not in SHARED_MAIL and one.split('@')[-1] == home:
                brokers.add(request['broker'])
    return found


def known_at(found, sender):
    """The brokers a sender is known to write for, from `desks`."""
    return {key for one, brokers in found.items() if (sender == one if '@' in one else under(addresses.plain_domain(sender), one)) for key in brokers}


def at_the_desk(state, sent, sender, words, arrived):
    """Whose mail this is, from a help desk known for several brokers or for one that is finished: (reference, how).
    The one it names. Naming none, it is listed for you to say ("desk"); about a finished one, it is left alone."""
    known = known_at(desks(state, sent), sender)
    waiting = [r for r, request in sent.items() if not closed(request) and (not arrived or arrived >= (request['sent_at'] or answers_from(request)) - clock.DAY)]
    theirs = [r for r in waiting if sent[r]['broker'] in known]
    named = [r for r in theirs if plainly_about(state, sent[r], words)]
    if len(named) == 1:
        return named[0], 'linked'
    others = [] if named else [r for r in waiting if r not in theirs and names_it(core_name(state['brokers'][sent[r]['broker']]['name']), words, '')]
    if len(others) == 1:
        return others[0], 'name'
    if not theirs or not named and any(plainly_about(state, request, words) for request in sent.values() if closed(request) and request['broker'] in known):
        return '', 'desk'
    return max(named or theirs, key=lambda r: sent[r]['sent_at'] or 0), 'desk'


def whose_desk(state, sent, ref, how, sender, words):
    """A help desk may answer for several brokers, so an address known from one of them does not settle whose mail this is.
    It goes to the one other broker it names; when it names none, only your own word makes it this one's. What is not
    settled is listed for you to say ("name")."""
    if plainly_about(state, sent[ref], words):
        return ref, how
    others = [r for r, request in sent.items() if r != ref and not closed(request) and request.get('sent_at')
              and names_it(core_name(state['brokers'][request['broker']]['name']), words, '')]
    if len(others) == 1:
        return others[0], 'linked' if vouched(state, others[0], sender) else 'name'
    return ref, how if vouched(state, ref, sender) else 'name'


def identify(state, sent, ref, how, raw, fallback):
    """One message taken apart: who sent it, its ID, whether it is a bounce, and the request it is about, if any."""
    message = email.message_from_bytes(raw, policy=email.policy.default)
    sender, part = addresses.sender(message['From']), message.get_body(('plain', 'html'))
    body = part.get_content() if part else ''
    stable = '\0'.join(str(v or '') for v in (message['From'], message['Date'], message['Subject'], body))
    ident = (message['Message-ID'] or '').strip() or ('sha256:' + hashlib.sha256(stable.encode('utf-8') if stable.strip('\0') else raw).hexdigest())
    full = (raw.decode('utf-8', 'replace') + ' '.join(str(piece.get_content()) for piece in message.walk() if piece.get_content_maintype() == 'text')).lower()  # decoded, so no line break splits an address
    bounce = how == 'bounce' or sender.split('@')[0] in DAEMONS or any(piece.get_content_type() == 'message/delivery-status' for piece in message.walk())
    words = str(message['Subject'] or '').lower() + ' ' + (html_text(body) if part and part.get_content_subtype() == 'html' else body).lower()
    among_several = ref is None and how == 'desk'  # settled below
    if ref is None:  # a bounce carries a copy of the letter's headers, and so its reference, in a part of its own
        ref = next((r for r in re.findall(r'req-[0-9a-f]{8}', full) if r in sent), '')
        if not ref and fallback:
            ref, how = fallback, 'domain'
        if not ref and how == 'service':
            ref = named_request(state, sent, full, email.utils.parseaddr(str(message['From'] or ''))[0], body.lower(), message['Subject'] or '')
        if not ref and how == 'form':
            ref = named_request(state, fresh_forms(state, sent), full, email.utils.parseaddr(str(message['From'] or ''))[0], body.lower(), message['Subject'] or '')
        if not ref and how == 'shared':  # two brokers of one group: the one it names, or below the one whose letter it answers
            among = sharing(state, sent, sender)
            told = [r for r in among if names_it(core_name(state['brokers'][sent[r]['broker']]['name']), words, '')]
            ref, how = (told[0], 'domain') if len(told) == 1 else ('', how)
        if not ref and how == 'desk':
            ref, how = at_the_desk(state, sent, sender, words, came_at(message))
    if how == 'linked':  # it may quote another of your requests: that one, then
        quoted = [r for r in re.findall(r'req-[0-9a-f]{8}', full) if r in sent]
        if quoted and ref not in quoted:
            ref, how = quoted[0], 'text'
        elif not quoted and not bounce and not among_several:
            ref, how = whose_desk(state, sent, ref, how, sender, words)
    elif how == 'domain' and ref and not bounce and vouched(state, ref, sender) and ref not in full:  # a domain you vouched for may be a help desk's too
        ref, how = whose_desk(state, sent, ref, how, sender, words)
    if not bounce:
        # A reply carries the ID your letter went out with (In-Reply-To, References, a quoted header): that names the
        # request better than the sender's domain, which two brokers of one group may share. With your reference in
        # the subject too, they must agree.
        carried = [r for r in sent if carries_sent_id(sent[r], full)]
        if len(carried) == 1 and (how != 'subject' or carried[0] == ref):
            ref, how = carried[0], 'replied'
        if how in ('domain', 'service', 'form', 'shared', 'desk'):
            owner = whose_number(state, sent, full)
            if owner and owner != ref:
                ref, how = owner, 'closed' if sent[owner]['state'] in replies.SETTLED else 'number'
    return {'message': message, 'sender': sender, 'part': part, 'body': body, 'ident': ident, 'full': full, 'bounce': bounce, 'ref': ref, 'how': how}


def words_of(message, part, body):
    """Its subject and text, as the rules read them."""
    return str(message['Subject'] or '') + '\n' + (html_text(body) if part and part.get_content_subtype() == 'html' or MARKUP.search(body) else body)[:replies.READ_LIMIT]


FORM_RULES = 4  # raise it when the rules for finding a form in a reply change, and waiting forms are looked at again


def read_confirms_again(state):
    """Requests waiting for you to confirm your email, where no link to confirm with was found: read the saved mail once
    more, as it may send you to their form instead. Returns the brokers moved to their form."""
    moved = []
    for request in list(state['requests'].values()):
        saved = next((r for r in reversed(request.get('replies') or []) if r.get('kind') == 'click_link'), None)
        if request['state'] != 'verify_email' or request.get('verify_link') or not saved or request['broker'] in state.get('skip', []):
            continue
        try:
            message = email.message_from_bytes(keep.path_of(state, request['ref'], saved['file']).read_bytes(), policy=email.policy.default)
            part = message.get_body(('plain', 'html'))
            text, links = words_of(message, part, part.get_content() if part else ''), links_in(message)
        except (errors.Oops, OSError, LookupError, ValueError):  # no copy, or one that cannot be read
            continue
        if replies.form_not_confirm(state, request, replies.without_our_words(text, replies.our_letters(state, request)), text, links):
            records.log(request, 'Their "confirm your email" mail, read again, sends you to their form.')
            saved['kind'] = replies.read_reply(state, request['ref'], text, links=links, to=came_to(state, message), at=came_at(message))['kind']
            moved.append(state['brokers'][request['broker']]['name'])
    return moved


def opt_out_form(state, request, said=''):
    """The form for opting out that their mail links, when it is not the one you have been to: from `said`, a mail being read now, then the saved copies, newest first."""
    broker = state['brokers'][request['broker']]
    tried = [formcheck.request_form(state, request), *filter(None, [request.get('named_form')])]
    found = formcheck.opt_out_form(said, broker, tried)
    if found:
        return found
    for saved in reversed(request.get('replies') or []):
        if saved.get('kind') in ('unconfirmed', 'bounced'):
            continue
        try:
            message = email.message_from_bytes(keep.path_of(state, request['ref'], saved['file']).read_bytes(), policy=email.policy.default)
            part = message.get_body(('plain', 'html'))
            text = formcheck.with_links(words_of(message, part, part.get_content() if part else ''), links_in(message))
        except (errors.Oops, OSError, LookupError, ValueError):  # no copy, or one that cannot be read
            continue
        found = formcheck.opt_out_form(text, broker, tried)
        if found:
            return found
    return ''


def read_opt_outs_again(state):
    """A mail to finish an opt-out, once filed as "received" or "unclear": the last reply of each open request, from the
    past two weeks, is read once more. Returns the brokers now waiting for you to click."""
    moved = []
    for request in list(state['requests'].values()):
        if request['state'] in (*CLOSED, 'verify_email', 'ignored') or request.get('opt_out_read_again') or request['broker'] in state.get('skip', []):
            continue
        request['opt_out_read_again'] = True
        saved = (request.get('replies') or [{}])[-1]
        if saved.get('kind') not in ('received', 'unclear') or saved.get('at', 0) <= request.get('set_at', 0) or saved.get('at', 0) < clock.now() - 14 * clock.DAY or any('You confirmed your email' in line for line in request['log']):
            continue
        try:
            message = email.message_from_bytes(keep.path_of(state, request['ref'], saved['file']).read_bytes(), policy=email.policy.default)
            part = message.get_body(('plain', 'html'))
            text, links = words_of(message, part, part.get_content() if part else ''), links_in(message)
        except (errors.Oops, OSError, LookupError, ValueError):  # no copy, or one that cannot be read
            continue
        if replies.finishes_opt_out(replies.without_our_words(text, replies.our_letters(state, request))):
            records.log(request, 'Their last mail, read again, asks you to click a link to finish your opt-out.')
            saved['kind'] = replies.read_reply(state, request['ref'], text, links=links, to=came_to(state, message), at=came_at(message))['kind']
            if saved['kind'] == 'click_link':
                moved.append(state['brokers'][request['broker']]['name'])
    return moved


def read_left_alone_again(state):
    """Mail left alone or misread before the rules knew it: a refusal for the state you live in, a message waiting in
    their portal, a link to confirm who you are. The past month's mail of each open request is read once more, newest first.
    Only mail from the broker itself, or from its privacy-form service, that passed your mail provider's checks.
    Returns what was found, as {broker, kind}."""
    found = []
    for request in list(state['requests'].values()):
        if request['state'] in (*CLOSED, 'draft') or request.get('verify_access') or request.get('left_read_again') == LEFT_RULES or request['broker'] in state.get('skip', []):
            continue
        looked, request['left_read_again'] = request.get('left_read_again'), LEFT_RULES
        broker = state['brokers'][request['broker']]
        for saved in reversed(request.get('replies') or []):
            if saved.get('at', 0) <= request.get('set_at', 0):
                break  # you set its status after that mail came
            if saved.get('kind') not in ('unconfirmed', 'unclear', 'received', 'use_form', 'moved', 'wants_details') or saved.get('at', 0) < clock.now() - 30 * clock.DAY:
                continue
            try:
                message = email.message_from_bytes(keep.path_of(state, request['ref'], saved['file']).read_bytes(), policy=email.policy.default)
                part = message.get_body(('plain', 'html'))
                text = words_of(message, part, part.get_content() if part else '')
            except (errors.Oops, OSError, LookupError, ValueError):  # no copy, or one that cannot be read
                continue
            sender, words = addresses.sender(message['From']), replies.without_our_words(text, replies.our_letters(state, request))
            theirs = any(under(addresses.plain_domain(sender), d) for d in formcheck.their_domains(broker) if d not in SHARED_MAIL) or saved.get('how') in ('service', 'linked') and form_service(sender) or vouched(state, request['ref'], sender)
            kind = replies.classify(words, state.get('learned', ()))
            each = kind == 'each_email' and not request.get('rounds')
            if saved['kind'] == 'wants_details' and not (kind == 'received' and request['state'] == 'sent'):
                continue
            if request['state'] == 'message' and not each:
                continue  # you have their message to read as it is
            if not each and saved['kind'] not in ('received', 'unclear', 'unconfirmed', 'moved', 'wants_details') and (looked or 0) >= 3 or any(re.search(r'\bAnswer written|Form submitted|You (?:confirmed|marked|searched)', line) and line[:10] > clock.day(saved['at']) for line in request['log']):
                break  # they, or you, moved on since
            knows = (saved['kind'] == 'unclear' and kind in ('done', 'use_form', 'no_record', 'wants_details', 'wants_work', 'log_in')
                     or saved['kind'] in ('unclear', 'unconfirmed') and not by_form(request) and kind in ('wants_work', 'wants_ad_id')
                     or saved['kind'] == 'unconfirmed' and not by_form(request) and kind == 'use_form' and bool(re.search(replies.NOT_BY_EMAIL, words, re.I))
                     or saved['kind'] == 'unconfirmed' and by_form(request) and (kind in ('no_record', 'done', 'turned_away') or kind == 'new_message' and news_in(request, kind, words, saved['at']))
                     # An answer from their own domain that did not name your letter, once left alone and now read as an answer.
                     or saved['kind'] == 'unconfirmed' and request['state'] == 'sent' and not by_form(request) and saved.get('how') == 'domain' and kind in ('received', 'done', 'no_record') and bool(re.search(ABOUT_PRIVACY, words, re.I)))
            # A receipt once taken for a demand, a new address or nothing at all: their request is waiting on them, not on you.
            receipt = kind == 'received' and request['state'] in ('sent', 'acknowledged') and saved['kind'] in ('unconfirmed', 'unclear', 'moved', 'wants_details') and (saved.get('how') in ('replied', 'subject') or saved.get('how') in ('domain', 'service', 'linked') and bool(re.search(ABOUT_PRIVACY, words, re.I)))
            knows = knows or receipt
            knows = knows or saved['kind'] in ('unconfirmed', 'unclear', 'received') and last_step(request, words)  # the link to the form that finishes it
            own_form = saved['kind'] == 'unconfirmed' and not by_form(request) and sends_to_own_form(request, broker, message, kind)
            asks = kind == 'click_link' and saved['kind'] == 'unconfirmed' and (re.search(replies.IDENTITY_LINK + '|' + replies.CONFIRM_HERE + '|' + replies.ACTION_VERIFY + '|' + replies.FINISH_CLICK, words, re.I) or replies.reply_word(words)[0] or by_form(request) and replies.verify_code(words)[0])
            twin = request['state'] == 'verify_email' and saved['kind'] == 'received' and abs(saved['at'] - (request.get('verify_at') or 0)) <= replies.SAME_MOMENT  # each address of yours got a link of its own
            # A receipt, or a new address, that says something plainer further on. Only while nothing but receipts came after it.
            plainer = (saved['kind'] in ('received', 'moved') and (kind in ('done', 'no_record', 'use_form', 'wants_ad_id', 'wants_work', 'log_in') or kind == 'click_link' and bool(re.search(replies.CONFIRM_HERE, words, re.I)))
                       and all(r.get('kind') in ('received', 'unclear', 'unconfirmed') or twin and r.get('kind') == 'click_link' for r in request['replies'][request['replies'].index(saved) + 1:]))
            theirs = theirs or (plainer or receipt) and saved.get('how') in ('replied', 'subject')  # it answered your own letter
            asks = asks or plainer and kind == 'click_link'
            if asks and any('You confirmed your email' in line and line[:10] >= clock.day(saved['at']) for line in request['log']):
                continue  # you did since
            if request['state'] == 'verify_email' and not (asks and twin or asks and saved['at'] > max((r['at'] for r in request['replies'] if r.get('kind') == 'click_link'), default=0)):
                continue  # only a newer link takes the place of the one you have
            if not theirs or fails_sender_checks(message) and not own_form or not (asks or knows or plainer or each or own_form or kind in ('turned_away', 'new_message') and not looked):  # those were found the first time, and you may have dealt with them
                continue
            records.log(request, 'Their mail of ' + clock.day(saved['at']) + ', read again.')
            saved['kind'] = replies.read_reply(state, request['ref'], text, links=links_in(message), to=came_to(state, message), at=came_at(message))['kind']
            found.append({'broker': broker['name'], 'kind': saved['kind']})
            if saved['kind'] != 'click_link':
                break
    return found


def show_what_they_ask(state):
    """Brokers that ask for your phone's advertising ID or where you work once waited as "received", where nobody saw it:
    they go under Messages to Read. Returns them, as {broker, kind}."""
    found = []
    for request in state['requests'].values():
        kind = 'wants_ad_id' if request.get('ad_id') else 'wants_work' if request.get('work_detail') else ''
        if not kind or request['broker'] in state.get('skip', []):
            continue
        request.pop('ad_id', None)
        request.pop('work_detail', None)
        if request['state'] == 'acknowledged':
            records.asks_you(request, kind)
            found.append({'broker': state['brokers'][request['broker']]['name'], 'kind': kind})
    return found


def find_confirms(state):
    """Confirmations that wait with neither a link nor a code: their mail is looked at once more, and any other of that day
    that asks for something else. Returns what was found, as {broker, what}."""
    found = []
    for request in state['requests'].values():
        if request['state'] != 'verify_email' or any(request.get(k) for k in ('verify_link', 'verify_code', 'verify_reply', 'verify_access')) or request['broker'] in state.get('skip', []):
            continue
        asked = sorted((r for r in request.get('replies') or [] if r.get('kind') == 'click_link'), key=lambda r: r.get('at', 0), reverse=True)
        broker, links, code = state['brokers'][request['broker']], [], ('', '')
        near = replies.SAME_MOMENT if any('You confirmed your email' in line for line in request['log']) else clock.DAY
        for saved in [r for r in asked if r.get('at', 0) >= asked[0].get('at', 0) - near]:
            try:
                message = email.message_from_bytes(keep.path_of(state, request['ref'], saved['file']).read_bytes(), policy=email.policy.default)
                part = message.get_body(('plain', 'html'))
                text = words_of(message, part, part.get_content() if part else '')
            except (errors.Oops, OSError, LookupError, ValueError):  # no copy, or one that cannot be read
                continue
            link = replies.verify_link(broker, links_in(message), bool(request.get('verify_opt_out')))[0]
            about = replies.subject_says(message['Subject'] or '')
            if link and link not in [old for old, _ in links] and (saved.get('at', 0) >= asked[0].get('at', 0) - replies.SAME_MOMENT or about not in [said for _, said in links]):
                links.append([link, about])
            code = code if code[0] else replies.verify_code(text)
        if links or code[0]:
            what = 'link' if links else 'code'
            request.update(verify_link=links[0][0] if links else '', verify_about=links[0][1] if links else '', verify_more=links[1:], verify_code=list(code) if code[0] else [])
            records.log(request, 'Their mail of ' + clock.day(asked[0]['at']) + ', read again, has a ' + what + ' to confirm with.')
            found.append({'broker': broker['name'], 'what': what})
    return found


PUT_RIGHT_RULES = 10  # counts up when put_right learns more


def saved_mail(state, request, saved):
    """The copy kept of one reply, and its words as the rules read them, or (None, '')."""
    try:
        message = email.message_from_bytes(keep.path_of(state, request['ref'], saved['file']).read_bytes(), policy=email.policy.default)
        part = message.get_body(('plain', 'html'))
        return message, words_of(message, part, part.get_content() if part else '')
    except (errors.Oops, OSError, LookupError, ValueError):  # no copy, or one that cannot be read
        return None, ''


def only_about(state, to, theirs):
    """Whether their mail names the one address of yours it came to, and none of the others."""
    return bool(to) and [a.lower() for a in mailboxes.own_addresses(state) if a.lower() in theirs.lower()] == [to.lower()]


def closed_for_another(state, request, to):
    """Whether what closed the request was only about other addresses of yours than `to`: each mailbox is read in turn, so
    an older mail about this one may be read after it."""
    if not to or closed_at(request) == request.get('set_at'):
        return False
    said = [saved_mail(state, request, r) for r in request.get('replies') or () if r.get('kind') in replies.SETTLED]
    return bool(said) and all(message and came_to(state, message).lower() != to.lower() and only_about(state, came_to(state, message), text) for message, text in said)


def other_address(state, request, to, theirs):
    """They finished it for the one address of yours their mail came to and names. The mail about another of your addresses
    that still waits for you to log in or confirm, as (text, links, address, when), or None."""
    if request.get('rounds') or not only_about(state, to, theirs):
        return None
    waits = {}
    for saved in request.get('replies') or ():  # oldest first
        if saved.get('kind') not in ('log_in', 'click_link', *replies.SETTLED) or saved.get('at', 0) <= request.get('set_at', 0):
            continue
        message, text = saved_mail(state, request, saved)
        if not message:
            continue
        whose = came_to(state, message)
        if saved['kind'] in replies.SETTLED or saved['kind'] == 'click_link' and any('You confirmed your email' in line and line[:10] >= clock.day(saved['at']) for line in request['log']):
            waits.pop(whose, None)
        elif whose and whose.lower() != to.lower():
            waits[whose] = (text, links_in(message), whose, saved['at'])
    return max(waits.values(), key=lambda w: w[3], default=None)


def read_as_receipt(state, request, kept):
    """The newest mail kept as a plain "we got it" that sends you to their form, or says they hold nothing, or None."""
    for saved in sorted((r for r in kept if r['kind'] == 'received' and r.get('at', 0) >= request.get('sent_at', 0)), key=lambda r: r.get('at', 0), reverse=True):
        try:
            message = email.message_from_bytes(keep.path_of(state, request['ref'], saved['file']).read_bytes(), policy=email.policy.default)
            part = message.get_body(('plain', 'html'))
            text = words_of(message, part, part.get_content() if part else '')
        except (errors.Oops, OSError, LookupError, ValueError):
            continue
        if replies.classify(replies.without_our_words(text, replies.our_letters(state, request)), state.get('learned', ())) in ('use_form', 'no_record'):
            return saved
    return None


NO_DEMAND = {'wants_details': ('no_record',), 'wants_id': ('no_record',), 'wants_ad_id': ('no_record', 'received')}  # a demand they never made: what the mail says after all


def last_demand(kept):
    """The newest mail kept as a demand for details, an ID or an advertising ID, with nothing but receipts after it, or None."""
    for saved in sorted(kept, key=lambda r: r.get('at', 0), reverse=True):
        if saved['kind'] != 'received':
            return saved if saved['kind'] in NO_DEMAND else None
    return None


def agreed_since(state, request):
    """Whether they asked for a detail only you may send, and a later mail of theirs, kept as a receipt, says they will do it without."""
    kept = sorted(request.get('replies') or (), key=lambda r: r.get('at', 0))
    asked = max((r.get('at', 0) for r in kept if r.get('kind') == request.get('asks')), default=None)
    if asked is None:
        return False
    for saved in kept:
        if saved.get('kind') == 'received' and saved.get('at', 0) > max(asked, request.get('set_at') or 0):
            text = saved_mail(state, request, saved)[1]
            if replies.agrees(request, replies.without_our_words(text, replies.our_letters(state, request))):
                return True
    return False


def put_right(state):
    """Requests moved on by a reply that did not say so, looked at once for each set of rules: a receipt that came along with their mail to
    confirm took it off your list; an opt-out that leaves the deletion for later closed the request; a question about where
    you work, or for your phone's advertising ID, was answered as a refusal; a mail that sends you to their form, or asks for
    that ID, closed the request as if they held nothing; a mail that sends you to their form, or says they hold nothing,
    was taken for a plain receipt; one that found nothing, refused, only opted you out, or left the real answer in their portal was taken for a deletion; one that holds nothing, or is deleting you, was taken for a demand. The mail behind it is read once more. Returns what was found, as {broker, kind}."""
    found = []
    for request in state['requests'].values():
        kept = [r for r in request.get('replies') or [] if r.get('kind') not in ('unconfirmed', 'unclear')]
        if request.get('put_right') == PUT_RIGHT_RULES or request['state'] not in ('acknowledged', 'done', 'no_record', 'answered', 'refused', 'message') or not kept or request['broker'] in state.get('skip', []) or request.get('rounds'):
            continue
        request['put_right'] = PUT_RIGHT_RULES
        if agreed_since(state, request):
            replies.stop_asking(request)
            found.append({'broker': state['brokers'][request['broker']]['name'], 'kind': 'received'})
            continue
        now, last = request['state'], max(kept, key=lambda r: r.get('at', 0))
        if now == 'acknowledged':  # their mail to confirm, with nothing after it but receipts of the same moment
            asked = [r for r in kept if r['kind'] == 'click_link']
            saved = max(asked, key=lambda r: r.get('at', 0)) if asked and last['at'] <= max(r.get('at', 0) for r in asked) + replies.SAME_MOMENT else None
            if saved and (not any(r['kind'] == 'received' and abs(r.get('at', 0) - saved['at']) <= replies.SAME_MOMENT for r in kept) or any('You confirmed your email' in line and line[:10] >= clock.day(saved['at']) for line in request['log'])):
                saved = None
            wanted = ('click_link',)
            if not saved and not any('form submitted' in line.lower() for line in request['log']):
                saved, wanted = read_as_receipt(state, request, kept), ('use_form', 'no_record')
        else:
            saved = last if last['kind'] == (now if now in ('done', 'no_record') else 'refused') else None
            if now == 'done' and last['kind'] == 'received':  # an opt-out finished first, and then word that the deletion is still to come
                saved = next((r for r in kept if r['kind'] == 'done'), None) if replies.deletion_to_come(state, request) else None
            wanted = {'done': ('received', 'no_record', 'turned_away', 'new_message', 'unclear'), 'no_record': ('use_form', 'wants_ad_id')}.get(now, ('wants_work', 'wants_ad_id'))
            if now in ('answered', 'refused', 'message') and (not saved or now == 'message'):
                saved = last_demand(kept)
                wanted = NO_DEMAND[saved['kind']] if saved else ()
        if not saved or saved.get('at', 0) <= request.get('set_at', 0) or saved.get('at', 0) < clock.now() - 30 * clock.DAY or now == 'done' and sum(r['kind'] == 'done' for r in kept) > 1:
            continue
        try:
            message = email.message_from_bytes(keep.path_of(state, request['ref'], saved['file']).read_bytes(), policy=email.policy.default)
            part = message.get_body(('plain', 'html'))
            text = words_of(message, part, part.get_content() if part else '')
        except (errors.Oops, OSError, LookupError, ValueError):  # no copy, or one that cannot be read
            continue
        words = replies.without_our_words(text, replies.our_letters(state, request))
        reads = replies.classify(words, state.get('learned', ()))
        if reads not in wanted and not (now == 'done' and reads == 'done' and replies.opt_out_alone(request, words)):
            continue
        records.log(request, 'Their mail of ' + clock.day(saved['at']) + ', read again.')
        if now in ('done', 'no_record'):
            request['state'] = 'sent'
        elif now != 'acknowledged':  # what was answered to a refusal they never gave counts for nothing
            demand = saved['kind'] in NO_DEMAND
            if demand:
                records.clear_mail(state, lambda item: item['ref'] == request['ref'], sent=False)
                for old in ('before_message', 'message_link', 'asks'):
                    request.pop(old, None)
            request['state'], request['answers'] = 'sent' if demand else 'answered', [kind for kind in request['answers'] if kind not in ('refused', 'final_notice', saved['kind'])]
            request.pop('notice_due', None)
        saved['kind'] = replies.read_reply(state, request['ref'], text, links=links_in(message), to=came_to(state, message), at=came_at(message))['kind']
        found.append({'broker': state['brokers'][request['broker']]['name'], 'kind': saved['kind']})
    return found


def read_details_again(state):
    """Mail that sends you to a form, once answered by email as if it asked for more details: the past month's mail of each
    request answered so is read once more. What was answered counts for nothing there, as they take no requests by email.
    Returns the brokers moved to their form, as {broker, form}."""
    found = []
    for request in state['requests'].values():
        if (request['state'] not in ('answered', 'refused') or 'wants_details' not in request['answers'] or request.get('via') == 'form' or request.get('details_read_again')
                or request['broker'] in state.get('skip', [])):
            continue
        request['details_read_again'] = True
        broker = state['brokers'][request['broker']]
        for saved in reversed(request.get('replies') or []):
            if saved.get('at', 0) <= request.get('set_at', 0) or saved.get('at', 0) < clock.now() - 30 * clock.DAY:
                break  # too old, or you set the status since
            if saved.get('kind') != 'wants_details':
                continue
            try:
                message = email.message_from_bytes(keep.path_of(state, request['ref'], saved['file']).read_bytes(), policy=email.policy.default)
                part = message.get_body(('plain', 'html'))
                text, links = words_of(message, part, part.get_content() if part else ''), links_in(message)
            except (errors.Oops, OSError, LookupError, ValueError):  # no copy, or one that cannot be read
                continue
            words = replies.without_our_words(text, replies.our_letters(state, request))
            if (replies.classify(words, state.get('learned', ())) != 'use_form' or formcheck.unusable_form(request)
                    or not formcheck.form_link(formcheck.with_links(text, links), broker, person.for_broker(person.need_profile(state), broker), request['ref'])):
                continue
            records.clear_mail(state, lambda item: item['ref'] == request['ref'], sent=False)
            request['answers'] = [kind for kind in request['answers'] if kind not in ('wants_details', 'final_notice')]
            request.pop('notice_due', None)
            request['state'] = 'sent'
            records.log(request, 'Their mail of ' + clock.day(saved['at']) + ', read again, sends you to their form.')
            saved['kind'] = replies.read_reply(state, request['ref'], text, links=links, to=came_to(state, message), at=came_at(message))['kind']
            found.append({'broker': broker['name'], 'form': formcheck.request_form(state, request)})
            break
    return found


def read_forms_again(state):
    """Forms waiting for you: read the saved reply that sent you there once more, as the rules for finding the form in it
    get better. A form that came from somewhere else than that reply stays. Returns what was found, as {ref, broker, form, named}."""
    found = []
    for request in state['requests'].values():
        if (not records.form_waiting(request) or request.get('form_by_you') or formcheck.last_page(request) or request['broker'] in state.get('skip', []) or request.get('form_read_again') == FORM_RULES):
            continue
        request['form_read_again'] = FORM_RULES
        broker, before = state['brokers'][request['broker']], request.get('named_form')
        if formcheck.looks_like_policy(request.get('form_url') or '') and any('Their form link was their home page' in line for line in request['log']):
            request.pop('form_url')  # older rules never looked for a form on the home page itself: it is read once more
            request.pop('policy_read', None)
        had = request.get('form_url') and formcheck.known_form(state, request)
        for saved in reversed([r for r in request.get('replies') or [] if r.get('kind') == 'use_form']):
            try:
                message = email.message_from_bytes(keep.path_of(state, request['ref'], saved['file']).read_bytes(), policy=email.policy.default)
                part = message.get_body(('plain', 'html'))
                text, links = words_of(message, part, part.get_content() if part else ''), links_in(message)
            except (errors.Oops, OSError, LookupError, ValueError):  # no copy, or one that cannot be read
                continue
            profile = person.for_broker(person.need_profile(state), broker)
            if had:  # changed only when that very reply gave it, and is now read as giving a better one
                better = formcheck.form_link(formcheck.with_links(text, links), broker, profile, request['ref'])
                if not better or better == had or had not in [url for url, words in links] and had not in text:
                    break
            link = formcheck.keep_form(state, request, text, links, profile)
            named = request.get('named_form', '')
            if link:
                records.log(request, 'Their reply, read again, names their form: ' + link + '.')
            elif named and named != before:
                records.log(request, 'Their reply, read again, names a form on another site: ' + named + '.')
            if link or named and named != before:
                found.append({'ref': request['ref'], 'broker': broker['name'], 'form': link, 'named': named})
            if link or named:
                break
    return found


def left_alone(state, key, ident):
    """Whether you ignore this broker: its mail changes nothing, is not listed and is not kept. Its ID is noted, so
    that the mail can be read after all once you unignore the broker."""
    if key not in state.get('skip', []):
        return False
    state.setdefault('ignored_mail', {}).setdefault(key, []).append(ident)
    return True


def came_at(message):
    """When a mail says it was sent, in seconds, or None. "-0000" means UTC from a server that does not say where it is; Python
    hands that back with no time zone, which would read as this computer's own."""
    try:
        said = email.utils.parsedate_to_datetime(str(message['Date']))
        return (said if said.tzinfo else said.replace(tzinfo=datetime.timezone.utc)).timestamp()
    except (TypeError, ValueError, IndexError, OverflowError):
        return None


def came_to(state, message):
    """Which of your addresses a mail was sent to, or ''."""
    named = {address.lower() for _, address in email.utils.getaddresses([str(v) for header in ('To', 'Delivered-To', 'X-Original-To', 'Cc') for v in message.get_all(header, [])])}
    return next((a for a in mailboxes.own_addresses(state) if a.lower() in named), '')


def answers_subject(request, subject):
    """Whether this is "Re:" and the start of your letter's subject, long enough that nothing else begins so."""
    plain = ' '.join(str(subject or '').lower().split())
    start = re.sub(r'^(?:(?:re|aw|sv|antw)\s*:\s*)+', '', plain)
    cut = re.sub(r'\s*(?:\.{3}|\u2026)$', '', start)
    return start != plain and len(cut) >= SUBJECT_START and ' '.join(str(request.get('subject') or '').lower().split()).startswith(cut)


def recent(message, days=30):
    return (came_at(message) or 0) > clock.now() - days * clock.DAY


def judge_message(state, profile, sent, mine, seen, ref, how, raw, fallback, lookup, note):
    found = identify(state, sent, ref, how, raw, fallback)
    message, sender, part, body, ident, full, bounce, ref, how = (found[k] for k in ('message', 'sender', 'part', 'body', 'ident', 'full', 'bounce', 'ref', 'how'))
    if yours(profile, mine, sender):
        return None
    if ident in seen:
        arrived = came_at(message)
        if not look_twice({'passed': passed_over(state)}, ident, sender, arrived):
            return None
        state['second_look'] = state.get('second_look', [])[-HELD:] + [keep.key(ident)]
        words = words_of(message, part, body)
        reads = replies.classify(words, state.get('learned', ()))
        if not ref or not news_in(sent[ref], reads, words, arrived) and not missed_answer(sent[ref], reads, words, arrived):
            return None
    note['ident'] = ident
    seen.add(ident)  # downloaded once, read once: a bounce of other mail, or of an old address, is not fetched again
    if not ref and how in ('service', 'form', 'shared') and not bounce and recent(message):
        seen.discard(ident)  # looked at again: the form it answers may not be marked submitted yet, or one of two that share an address may close
    if not ref or left_alone(state, sent[ref]['broker'], ident):
        return None
    broker = state['brokers'][sent[ref]['broker']]
    # A bounce counts only if it names the address the letter goes to now, wherever it was found: a letter sent
    # again to a corrected address has not bounced. A server still trying ("Action: delayed") has not given up.
    if bounce and (broker.get('email') or '\0').lower() not in full:
        return None
    text = replies.above_the_quote(sent[ref], words_of(message, part, body))
    actions = re.findall(r'^action:\s*([a-z]+)', full, re.M)
    if bounce and actions and 'failed' not in actions:
        return {'ref': ref, 'broker': broker['name'], 'kind': 'delayed', 'answer': None, 'meaning': 'Your mail server has not delivered the letter yet and is still trying. Nothing changed; if it gives up, that bounce will be read.'}
    forged = fails_sender_checks(message)
    if bounce and not believed_bounce(profile, sent[ref], broker, sender, full, forged):
        return {'ref': ref, 'broker': broker['name'], 'kind': 'unconfirmed', 'reads_as': replies.classify(text), 'subject': addresses.printable(message['Subject'])[:200], 'answer': None,
                'meaning': 'This says your letter bounced, but it came from ' + (sender or 'an unknown address') + ', which is neither your own mail provider nor the broker, '
                           'and it does not carry the ID your letter went out with. Anyone can put "mailer-daemon" in front of their own domain, so I changed nothing. '
                           'If your letter really did not arrive, paste this with "reply".'}
    if how == 'closed':
        words = replies.without_our_words(text, replies.our_letters(state, sent[ref]))
        if not bounce and not forged and replies.classify(words, state.get('learned', ())) in ('done', 'no_record'):
            replies.answered_the_rest(state, sent[ref], text)
        if bounce or forged or not replies.still_needs_you(state, sent[ref], replies.classify(words, state.get('learned', ())), words, came_to(state, message), came_at(message)):
            return None
        return replies.read_reply(state, ref, text, links=links_in(message), to=came_to(state, message), at=came_at(message))
    # A form never carried a reference brokers quote back, so a reply about one counts without it when it plainly
    # answers a request: confirm your email, deleted, nothing held, received.
    plainly = '' if bounce else replies.classify(text, state.get('learned', ()))
    # A letter answered through a privacy-form service that names the broker (OneTrust writing as "Adstra Digital")
    # counts as mail from the broker's own domain does.
    form_reply = plainly in FORM_KINDS if by_form(sent[ref]) else how in ('domain', 'service') and plainly in LETTER_KINDS and bool(re.search(ABOUT_PRIVACY, text, re.I))
    # Word that privacy requests sent by email go nowhere is about your letter, unless you have used their form since.
    form_reply = form_reply or how in ('domain', 'service') and plainly == 'use_form' and not by_form(sent[ref]) and bool(re.search(replies.NOT_BY_EMAIL, ' '.join(text.split()), re.I))
    form_reply = form_reply or how in ('domain', 'service') and plainly in ('use_form', 'unclear', 'received') and last_step(sent[ref], text)
    # From an address you linked yourself, whatever it plainly says counts, as long as it is about a privacy request.
    # A "confirm your email" after a form often does not say what it is about; it only shows you the link.
    if how == 'linked':
        form_reply = plainly not in ('', 'unclear') and bool(re.search(ABOUT_PRIVACY, text, re.I)) or by_form(sent[ref]) and plainly == 'click_link'
    # So does one under your letter's own subject, cut off before the reference as some ticket systems do.
    form_reply = form_reply or not bounce and how in ('domain', 'linked') and answers_subject(sent[ref], message['Subject'])
    if how in ('domain', 'service', 'linked') and ref not in full and not (bounce and carries_sent_id(sent[ref], full)) and not form_reply:
        whose = ', the broker\'s own domain,' if how == 'domain' else ', which you linked to ' + broker['name'] + ',' if how == 'linked' else ', a privacy-form service ' + broker['name'] + ' uses,'
        return {'ref': ref, 'broker': broker['name'], 'kind': 'unconfirmed', 'reads_as': replies.classify(text), 'subject': addresses.printable(message['Subject'])[:200], 'answer': None,
                'meaning': 'Mail came from ' + sender + whose + ' but it does not name your request, so I changed nothing: it could be about something else, such as an account you hold with them. Read it yourself; if it answers your request, paste it with "reply".'}
    if forged and not bounce and not sends_to_own_form(sent[ref], broker, message, plainly):
        return {'ref': ref, 'broker': broker['name'], 'kind': 'unconfirmed', 'reads_as': replies.classify(text), 'subject': addresses.printable(message['Subject'])[:200], 'answer': None,
                'meaning': 'Mail that says it is from ' + (sender or 'an unknown address') + ' did not pass your mail provider\'s checks that it really comes from that domain, so I changed nothing. '
                           'Read it yourself; if you are sure it is theirs, paste it with "reply".'}
    reads = replies.classify(text, state.get('learned', ())) if bounce else ''
    if bounce and reads != 'bounced':
        # A bounce says one thing: the letter did not arrive. Mail dressed as one (a "mailer-daemon" name, a delivery-report
        # part) skips the checks a reply must pass, so whatever else it says (deleted, use our form, write to another
        # address) is not acted on.
        return {'ref': ref, 'broker': broker['name'], 'kind': 'unconfirmed', 'reads_as': reads, 'subject': addresses.printable(message['Subject'])[:200], 'answer': None,
                'meaning': 'Mail from ' + (sender or 'an unknown address') + ' looks like a delivery report, but it does not plainly say your letter could not be delivered, so I changed nothing. '
                           'Read it yourself; if it answers your request, paste it with "reply".'}
    # From the broker's own domain, or, where that domain is one anyone can sign up at, from the broker's own address only.
    home = addresses.email_domain(broker.get('email'))
    theirs = sender == (broker.get('email') or '').lower() or home not in SHARED_MAIL and addresses.plain_domain(sender) == home
    # Their help desk (a broker.zendesk.com address), and their own name under another ending when the subject carries
    # your reference (broker.com answering a letter to broker.tv).
    theirs = theirs or addresses.plain_domain(sender) in helpdesk_names(home) or how == 'subject' and sister_domain(addresses.plain_domain(sender), home)
    # A form service writes for the broker: believed when it names the broker (how == 'service') or the request.
    theirs = theirs or form_service(sender) and (how == 'service' or ref in full)
    # A form request's broker may write from any of its own domains, not just its letter address's.
    theirs = theirs or form_reply and any(under(addresses.plain_domain(sender), d) for d in formcheck.their_domains(broker) if d not in SHARED_MAIL)
    # With your reference in the subject, any of the broker's own website domains (letters to altairci.com answered
    # from altairdata.com).
    theirs = theirs or how == 'subject' and any(under(addresses.plain_domain(sender), d) for d in formcheck.their_domains(broker) if d not in SHARED_MAIL)
    # A reply to the very letter you sent, carrying the ID it went out with, which only those it reached know: from
    # whoever answers for the broker (a parent company, an outside privacy desk). Checked above that it is not forged.
    theirs = theirs or how in ('replied', 'linked', 'yours', 'number')
    # A sender you said is theirs, on the dashboard ("It's theirs"): a parent company's domain, say.
    theirs = (theirs or vouched(state, ref, sender)) and how != 'desk'  # a help desk of several, and the mail names none of them
    if bounce or addresses.plain_domain(sender) and theirs:
        return replies.read_reply(state, ref, text, links=links_in(message), to=came_to(state, message), at=came_at(message))
    if how == 'form':
        if plainly == 'click_link' and addresses.plain_domain(sender):
            # You just sent this broker's form, and the mail names them and asks you to confirm: shown to you as that. It
            # settles nothing, and its link is offered only when it goes to their site or a privacy-form service.
            result = replies.read_reply(state, ref, text, links=links_in(message), to=came_to(state, message), at=came_at(message))
            result['meaning'] += ' It came from ' + sender + ', which I do not know, but it names them and came just after you filled in their form.'
            return result
        if not re.search(ABOUT_PRIVACY, text, re.I):
            return None
    return {'ref': ref, 'broker': broker['name'], 'kind': 'stranger', 'answer': None, 'sender': sender, 'subject': addresses.printable(message['Subject'])[:200],
            'meaning': 'A reply came from ' + (sender or 'an unknown address') + ', which is not the broker\'s own address, so I changed nothing. Read it yourself; if it is theirs, '
                       'press "It\'s theirs" in the dashboard box "Link Unknown Sender", and the tool reads it and counts that sender as theirs from then on.'}


MISSING_FOLDERS = 'Not read, because your mailbox has no folder by this name (check FDB_IMAP_FOLDERS): '


def mail_folders():
    """The folders to read, from FDB_IMAP_FOLDERS (comma separated), INBOX when it is not set. A mail rule can file
    the brokers' replies into a folder of their own, where a look at INBOX alone never finds them."""
    return [name.strip() for name in os.environ.get('FDB_IMAP_FOLDERS', 'INBOX').split(',') if name.strip()]


def imap_folder(name):
    """The folder name in the form IMAP takes (RFC 3501, 5.1.3). Plain ASCII stays as written, "&" becomes "&-", and
    every other run of letters goes into modified UTF-7, so "Données" becomes "Donn&AOk-es". imaplib sends a name as
    ASCII and stops at an accent. A name with a space, a quote or a backslash is quoted."""
    out, run = [], []

    def close_run():
        if run:
            out.append('&' + base64.b64encode(''.join(run).encode('utf-16-be')).decode('ascii').rstrip('=').replace('/', ',') + '-')
            run.clear()

    for letter in name:
        if ' ' <= letter <= '~':
            close_run()
            out.append('&-' if letter == '&' else letter)
        else:
            run.append(letter)
    close_run()
    wire = ''.join(out)
    return '"' + wire.replace('\\', '\\\\').replace('"', '\\"') + '"' if re.search(r'[ "\\]', wire) else wire


def replies_line(count):
    return str(count) + (' new reply' if count == 1 else ' new replies') + ' read from your mailboxes.'


def inbox(state, password=None, connect=imaplib.IMAP4_SSL, missing=None, lookups=True):
    """Read the brokers' replies straight from your own mailbox, the way a mail app does: this computer to your
    provider, nobody in between. It only looks, it changes nothing there, and it asks only for mail about your requests:
    mail whose subject carries one of your references, bounces, whose copy of your letter carries one, and mail from the
    domain of a broker with an open request, when no other open request shares that domain, since many brokers write
    back without the reference; all of it from the day the letter went out. It asks the server once for the list and
    once for the senders and subjects, and downloads only the messages it reads. A reply is acted on only when it comes from the broker's
    own mail domain and names the request, or is a bounce that names the address the letter goes to now and says the
    letter failed. Mail from the broker's domain that does not name the request, such as a receipt from a company you
    are also a customer of, is listed for you to read and changes nothing."""
    from . import tbmail
    ctx = reading_context(state)
    profile, out, seen, mine, sent, domains = ctx['profile'], [], ctx['seen'], ctx['mine'], ctx['sent'], ctx['domains']
    main_here = not mailboxes.main_via_thunderbird(state)  # else it is read below, through Thunderbird
    through = [a for a in mailboxes.via_thunderbird(state) if lookups or a == mailboxes.main_address(state)] if tbmail.direct(state) else []  # an older add-on hands their mail over itself
    host = imap_host(profile) if main_here else ''
    problem, watch = None, timings.Stopwatch('inbox check')
    try:
        if not main_here:
            raise Skip()
        own = outbound.own_settings(profile)
        with reach(connect, host, watch, main=True, own=own) as box:
            box.login(*own_login(profile['email'], password or os.environ.get('FDB_SMTP_PASS') or '', own))
            for folder in mail_folders():
                # A folder the server does not have answers NO and is passed over.
                if box.select(imap_folder(folder), readonly=True)[0] != 'OK':
                    if missing is not None:  # a typo in FDB_IMAP_FOLDERS would otherwise read nothing without a word
                        missing.append(folder)
                    continue
                scan(state, profile, box, sent, mine, seen, domains, out)
            if not os.environ.get('FDB_IMAP_FOLDERS'):  # and its spam folder: a "confirm your email" often lands there
                for folder in other_folders(box)[1:]:
                    if box.select(folder, readonly=True)[0] == 'OK':
                        scan(state, profile, box, sent, mine, seen, domains, out)
    except Skip:
        pass
    except imaplib.IMAP4.error as said:
        problem = errors.Oops('Your mailbox said no (' + str(said)[:120] + '). It wants an app password, and mail-app access (IMAP) switched on in your email settings.' + (' ' + outbound.USE_THUNDERBIRD if storage.windows() else ''))
    except Exception as failed:  # the other addresses are still read; then this is raised as it was
        problem = failed
    finally:  # mail already acted on stays recorded when a run stops partway; read again, a refusal would count twice
        state['read'] = sorted(seen)
    if lookups:
        try:
            read_other_addresses(state, profile, sent, mine, seen, domains, out, connect, watch)
        finally:
            state['read'] = sorted(seen)
            watch.write(type(problem).__name__ if problem is not None else '')
    else:
        watch.write(type(problem).__name__ if problem is not None else '')
    if through:
        try:
            tbmail.read_yours(state, through, ctx, out)
        except errors.Oops as failed:
            if main_here:  # your main mailbox was read all the same
                tbmail.WRONG.append(str(failed))
            else:
                problem = problem or failed
    if problem is not None:
        raise problem
    return out


SUBJECT_START = 40  # letters of your subject a cut-off one must still have


class Listed:
    """A mailbox that lists its own messages, instead of answering a mail server's commands: see tbmail.Box."""


class Skip(Exception):
    """Nothing to read here."""


def reading_context(state):
    """What reading any mailbox needs: your addresses, the requests that went out, the broker domains that each name one
    open request, the letters' own Message-IDs, and the mail already read."""
    profile = person.need_profile(state)
    keep.start(state)
    if state.get('second_rules') != SECOND_RULES:
        state['second_rules'], state['second_look'] = SECOND_RULES, []
    mine = {address.lower() for address in person.own_emails(profile)}
    sent = {ref: r for ref, r in state['requests'].items() if r['sent_at'] and r['state'] != 'draft'}
    domains = {}
    # A form you have not marked submitted counts only once you linked an address to its broker, or just after you opened it.
    unmarked = {ref: r for ref, r in state['requests'].items() if ref not in sent and records.form_waiting(r)
                and (any('@' in said for said in (state.get('also_from') or {}).get(r['broker'], ())) or ref in fresh_forms(state, {ref: r}))}
    # A broker whose only form wants an ID may still answer you: you may have asked through its contact form.
    walled = {ref: r for ref, r in state['requests'].items() if ref not in sent and r['state'] == 'id_wall'}
    for ref, request in [*sent.items(), *walled.items()]:
        broker = state['brokers'][request['broker']]
        found = {addresses.email_domain(broker.get('email'))}
        found |= set(helpdesk_names(addresses.email_domain(broker.get('email'))))
        found |= {d for d in (state.get('also_from') or {}).get(request['broker'], ()) if '@' not in d}  # domains you said are theirs too
        if by_form(request) or ref in walled:  # a form-only broker may have no letter address: its own website domains count
            found |= {d for d in formcheck.their_domains(broker) if not any(under(d, host) for host in formcheck.FORM_HOSTS)}
        for domain in sorted(d for d in found if d):
            if not closed(request) and domain not in SHARED_MAIL | {a.split('@')[-1] for a in mine} and ref not in domains.get(domain, []):
                domains.setdefault(domain, []).append(ref)
    sent.update({**unmarked, **walled})
    by_id = {ident.strip('<> ').lower(): ref for ref, r in sent.items() for ident in r.get('sent_ids') or () if ident.strip('<> ')}
    return {'profile': profile, 'mine': mine, 'sent': sent, 'domains': domains, 'desks': desks(state, sent), 'linked': linked_senders(state, sent), 'by_id': by_id, 'fresh': fresh_forms(state, sent), 'sites': their_sites(state, sent), 'names': their_names(state, sent), 'closed': closed_sites(state, sent), 'passed': passed_over(state), 'seen': set(state.get('read', [])), 'earlier': keep.earlier(state)}


def their_sites(state, sent):
    """The domains of each open request's broker, its website's too: {domain: references}. Mail from a name under one counts
    only when its subject is about privacy, as a website's domain also sends newsletters."""
    found = {}
    for ref, request in sent.items():
        if not closed(request) and request.get('sent_at'):
            for domain in formcheck.their_domains(state['brokers'][request['broker']]):
                if domain not in SHARED_MAIL and not under_any(domain, formcheck.FORM_HOSTS):
                    found.setdefault(domain, []).append(ref)
    return found


def their_names(state, sent):
    """Each open request's broker as one word, for mail from a web address that is just that: {reference: name}."""
    return {ref: squeezed(state['brokers'][r['broker']]['name'], legal=False) for ref, r in sent.items() if not closed(r) and r.get('sent_at')}


def passed_over(state):
    """What `look_twice` needs: the mail kept with a request, and the mail already looked at twice."""
    return keep.kept_keys(state) | set(state.get('second_look', []))


def look_twice(ctx, ident, sender, arrived):
    """Whether mail from a form service that was read, but belonged to no request then, is read once more: the rules may
    know its company or its wording by now."""
    return bool(arrived and arrived > clock.now() - SECOND_LOOK * clock.DAY and form_service(sender) and 'passed' in ctx and keep.key(ident) not in ctx['passed'])


def news_in(request, kind, text, arrived):
    """Whether mail looked at twice still asks something of you: a link to click or a message to read, that came after the
    letter went and that you have not dealt with since."""
    day, log = clock.day(arrived), request.get('log', [])
    if kind not in ('click_link', 'new_message') or arrived < (request.get('sent_at') or 0) - clock.DAY:
        return False
    number = replies.their_ref(text)
    if kind == 'click_link' and number and any(number in line for line in log):
        return False
    if kind == 'click_link' and number and (request.get('rounds') or any('Their reference: ' in line for line in log)):  # each address has a request and a link of its own: you followed another one
        return True
    since = r'You confirmed your email' if kind == 'click_link' else r'Reply: new_message|You read their message'
    return not any(line[:10] >= day and re.search(since, line) for line in log)


def missed_answer(request, kind, text, arrived):
    """Whether mail looked at twice is a receipt, or word that it is done, which a request still waiting for its first answer
    never got. Its number, where it has one, is not in the log."""
    number = replies.their_ref(text)
    return (kind in ('received', 'done', 'no_record') and request['state'] == 'sent' and not request.get('rounds') and arrived > max(request.get('sent_at') or 0, request.get('set_at') or 0)
            and not (number and any(number in line for line in request.get('log', []))))


def choose(ctx, head, arrived, quotes_ref, lookup):
    """Whether a message is about your requests, from its headers: (ref, how, fallback), or None. `arrived` is when it
    came, in seconds, or None. Most precise first: a reference in the subject, a reply to one of your letters, a bounce,
    an address you linked to a broker, the domain of a broker with an open request that no other open request shares (from the day before its letter went
    out), a privacy-form service, mail that sounds like an answer to a form you just sent, and last a reference quoted in the text."""
    sent, sender = ctx['sent'], addresses.sender(head['From'])
    ident = (head['Message-ID'] or '').strip()
    if ident in ctx['seen'] and (ctx.get('earlier') is None or keep.key(ident) in ctx['earlier']) and not look_twice(ctx, ident, sender, arrived) or yours(ctx['profile'], ctx['mine'], sender):
        return None
    ref = next((r for r in re.findall(r'req-[0-9a-f]{8}', str(head['Subject']).lower()) if r in sent), None)
    answers = {ctx['by_id'][i] for i in re.findall(r'<([^<>]+)>', (str(head['In-Reply-To'] or '') + ' ' + str(head['References'] or '')).lower()) if i in ctx['by_id']}
    refs = [r for r in ctx['domains'].get(addresses.plain_domain(sender), []) if not arrived or arrived >= (sent[r]['sent_at'] or answers_from(sent[r])) - clock.DAY]
    if ref:
        return ref, 'subject', None
    if len(answers) == 1:  # a reply to your letter, whatever its subject and wherever it comes from
        return None, 'replied', None
    if sender.split('@')[0] in DAEMONS:  # a bounce comes back to the mailbox that sent the letter, never to your other addresses
        return None if lookup else (None, 'bounce', refs[0] if len(refs) == 1 else None)
    known = set() if form_service(sender) else known_at(ctx['desks'], sender)
    if known and (len(known) > 1 or not any(r['broker'] in known and not closed(r) for r in sent.values())):
        return None, 'desk', None  # a help desk of several brokers, or of one that is finished: the mail names which
    linked = [r for r in ctx['linked'].get(sender, []) if not arrived or arrived >= answers_from(sent[r]) - clock.DAY]
    if len(linked) == 1:
        return linked[0], 'linked', None
    if len(refs) == 1:
        return refs[0], 'domain', None
    if len(refs) > 1 and re.search(ABOUT_PRIVACY, str(head['Subject'] or ''), re.I):  # opened only for that; it counts for the one it names
        return None, 'shared', None
    if form_service(sender):  # OneTrust and the like write for many brokers: the mail names which
        return None, 'service', None
    if len(refs) == 0 and re.search(ABOUT_PRIVACY, str(head['Subject'] or ''), re.I):
        # Mail about privacy from another desk of theirs: privacy.broker.com for broker.com, or their website's own domain.
        wide = {r for d, found in ctx.get('sites', {}).items() if under(addresses.plain_domain(sender), d) for r in found if not arrived or arrived >= sent[r]['sent_at'] - clock.DAY}
        if len(wide) == 1:
            return wide.pop(), 'domain', None
    if re.search(ABOUT_PRIVACY, str(head['Subject'] or ''), re.I):  # acmerewards.com for "Acme Rewards, LLC" at acme.com: listed for you to say
        own = company_name(addresses.plain_domain(sender), whole=True)
        alike = [r for r, name in ctx.get('names', {}).items() if len(own) >= 8 and name == own and (not arrived or arrived >= sent[r]['sent_at'] - clock.DAY)]
        if len(alike) == 1:
            return alike[0], 'name', None
    if not refs and re.search(ABOUT_PRIVACY, str(head['Subject'] or ''), re.I):  # a broker that closed your request may still need you
        over = {r for d, found in ctx.get('closed', {}).items() if under(addresses.plain_domain(sender), d) for r in found if arrived and arrived >= sent[r]['sent_at']}
        if len(over) == 1:
            return over.pop(), 'closed', None
    if ctx.get('fresh') and FORM_SUBJECT.search(str(head['Subject'] or '')) and (not arrived or arrived >= clock.now() - FORM_FRESH - clock.DAY):
        return None, 'text' if quotes_ref else 'form', None  # read for the broker it names
    if quotes_ref:
        return None, 'text', None
    return None


def place_message(state, raw, lookup=False, ctx=None):
    """One whole message, from any mailbox (Thunderbird hands them over one at a time): read for your requests exactly
    as a message found by IMAP is. Returns what it found, or None when it is not about your requests."""
    ctx = ctx or reading_context(state)
    try:
        head = email.message_from_bytes(raw, policy=email.policy.default)
        chosen = choose(ctx, head, came_at(head), b'req-' in raw.lower(), lookup)
    except Exception:
        return None
    if not chosen:
        return None
    ref, how, fallback = chosen
    try:
        return read_message(state, ctx['profile'], ctx['sent'], ctx['mine'], ctx['seen'], ref, how, raw, fallback, lookup)
    except Exception as problem:  # one odd message never stops the rest
        return unreadable(state, ctx['sent'], ctx['seen'], ref, raw, problem)
    finally:
        state['read'] = sorted(ctx['seen'])


def scan(state, profile, box, sent, mine, seen, domains, out, lookup=False):
    """Read the folder selected now: what is about your requests is acted on, and listed in `out`."""
    # One search for everything since the first letter went out, and three header lines of each; the matching is
    # done here. Two requests to the server however many letters are out, and a message read before is not
    # downloaded again. Nothing that came before a letter is an answer to it.
    linked = linked_senders(state, sent)
    by_link = {ref for refs in linked.values() for ref in refs}
    first = min((answers_from(r) if ref in by_link or r['state'] == 'id_wall' else r['sent_at'] or clock.now() for ref, r in sent.items()), default=0)
    wanted = []
    ctx = {'profile': profile, 'mine': mine, 'sent': sent, 'domains': domains, 'desks': desks(state, sent), 'linked': linked, 'fresh': fresh_forms(state, sent), 'sites': their_sites(state, sent), 'names': their_names(state, sent), 'closed': closed_sites(state, sent), 'passed': passed_over(state), 'seen': seen, 'earlier': keep.earlier(state),
           'by_id': {ident.strip('<> ').lower(): ref for ref, r in sent.items() for ident in r.get('sent_ids') or () if ident.strip('<> ')}}
    for number, head, arrived, quoting in (box.heads(first) if sent else []) if isinstance(box, Listed) else imap_heads(box, first, sent):
        try:  # header lines no parser takes are passed over, and the rest still looked at
            chosen = choose(ctx, head, arrived, quoting, lookup)
        except Exception:
            continue
        if chosen:
            wanted.append((chosen[0], number, chosen[1], chosen[2]))
    for ref, number, how, fallback in wanted:
        raw = box.whole(number) if isinstance(box, Listed) else next((item[1] for item in box.fetch(number, '(BODY.PEEK[])')[1] if isinstance(item, tuple)), None)
        if raw is None:  # a server may send no body: try again next time
            continue
        try:
            found = read_message(state, profile, sent, mine, seen, ref, how, raw, fallback, lookup)
        except Exception as problem:  # one odd message never stops the rest, nor every run after it
            found = unreadable(state, sent, seen, ref, raw, problem)
        if found:
            out.append(found)


def imap_heads(box, first, sent):
    """The messages in the folder selected now that came since `first`: (number, header lines, when it came, whether it
    quotes a reference in its text) for each."""
    status, found_ids = box.search(None, 'SINCE', imap_day(first)) if sent else ('OK', [b''])
    numbers = (found_ids[0] or b'').split() if status == 'OK' and found_ids else []
    # Mail that carries a reference only in its text: a privacy service's "your request is complete" quotes it there.
    try:
        status, texts = box.search(None, 'SINCE', imap_day(first), 'TEXT', 'req-') if numbers else ('NO', None)
        quoting = set((texts[0] or b'').split()) if status == 'OK' and texts else set()
    except Exception:  # a server that cannot search text still has every other way in
        quoting = set()
    for start in range(0, len(numbers), 500):
        for item in box.fetch(b','.join(numbers[start:start + 500]), '(INTERNALDATE BODY.PEEK[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID IN-REPLY-TO REFERENCES)])')[1]:
            if not isinstance(item, tuple):  # a server may slip another message's flag change in
                continue
            try:
                head, arrived = email.message_from_bytes(item[1], policy=email.policy.default), imaplib.Internaldate2tuple(item[0])
                one = (item[0].split()[0], head, time.mktime(arrived) if arrived else None, item[0].split()[0] in quoting)
            except Exception:
                continue
            yield one


SPAM_NAMES = ('bulk', 'spam', 'junk', 'bulk mail', 'junk e-mail', 'junk email', '[gmail]/spam')


def other_folders(box):
    """INBOX and the spam folder of one of your other mailboxes, as the server names them: confirmation mail from a
    broker often lands in spam. The spam folder is the one marked \\Junk, else the one with a usual name."""
    folders, by_name = ['INBOX'], None
    try:
        status, listed = box.list()
    except Exception:
        return folders
    for line in listed or [] if status == 'OK' else []:
        if isinstance(line, tuple):
            line = line[0]
        text = line.decode('utf-8', 'replace') if isinstance(line, bytes) else str(line)
        found = re.match(r'\((?P<flags>[^)]*)\)\s+(?:"[^"]*"|NIL)\s+(?P<name>.+)$', text.strip())
        if not found:
            continue
        name = found.group('name').strip()
        plain = name.strip('"').lower()
        if '\\junk' in found.group('flags').lower():
            return folders + [name]
        if by_name is None and plain in SPAM_NAMES:
            by_name = name
    return folders + [by_name] if by_name else folders


def read_other_addresses(state, profile, sent, mine, seen, domains, out, connect=imaplib.IMAP4_SSL, watch=None):
    """Read each of your other addresses that is set up for it, read-only. One that fails is noted for it and never
    stops the others, or the run."""
    for address, reader in sorted(mailboxes.readers(state).items()):
        if mailboxes.route(state, address) != 'direct':  # Thunderbird reads it, or nothing can
            continue
        secret = mailboxes.password(address)
        if not secret:
            reader['problem'] = ('No saved app password on this computer: run Setup.cmd again to add it.' if storage.windows()
                                 else 'No saved app password on this computer. To add it, run in a terminal: python3 anti_data_broker.py mailbox ' + address)
            continue
        try:
            own = reader.get('own') or {}
            with reach(connect, reader['host'], watch, 'other mailbox: ', own=own) as box:
                box.login(own.get('user') or address, secret)
                for folder in other_folders(box):
                    if box.select(folder, readonly=True)[0] != 'OK':
                        continue
                    scan(state, profile, box, sent, mine, seen, domains, out, lookup=True)
            reader.update(problem='', last_read=int(clock.now()))
        except imaplib.IMAP4.error as said:
            reader['problem'] = reader['host'] + ' said no (' + str(said)[:100] + '). Make a new app password, or choose the Mozilla Thunderbird Add-on for it.'
        except OSError as failed:
            reader['problem'] = 'Could not reach ' + reader['host'] + ' (' + (str(failed) or type(failed).__name__)[:100] + '). It is tried again next time.'
        except Exception as failed:
            reader['problem'] = 'Reading stopped partway (' + (str(failed) or type(failed).__name__)[:100] + '). It is tried again next time.'
