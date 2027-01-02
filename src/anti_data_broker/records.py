"""One request record: its reference, its log, and the mail queued for it."""

import re
import secrets

from . import clock, errors, laws, outbound, person


def unsent(state):
    """Every email waiting to go (first letters, then follow-ups), each to the address the broker list has now: a dead one is never used again."""
    items = [{'ref': r['ref'], 'label': 'request', 'subject': r['subject'], 'body': r['body']} for r in state['requests'].values() if r['state'] == 'draft' and r.get('via') != 'form']
    broker = lambda item: state['brokers'][state['requests'][item['ref']]['broker']]
    ignored = set(state.get('skip', []))  # a broker you ignore gets nothing more, whatever a later reply queued
    return [dict(item, to=broker(item)['email'], broker=broker(item)['name']) for item in items + [m for m in state.get('mail', []) if m['ref'] in state['requests']]
            if broker(item).get('email') and state['requests'][item['ref']]['broker'] not in ignored]


def mail_label(label):
    return label.replace('-', ' ').replace('_', ' ')


def new_ref():
    return 'req-' + secrets.token_hex(4)


def log(request, text):
    request.setdefault('log', []).append(clock.day(clock.now()) + '  ' + text)


def drop_confirm(request):
    """Their link or code to confirm your email with is no use any more."""
    for old in ('verify_link', 'verify_more', 'verify_about', 'verify_code', 'verify_opt_out', 'verify_access', 'verify_reply', 'verify_at'):
        request.pop(old, None)


SILENCE_DAYS = 14


def only_opted_out(request):
    """Whether it is closed because they opted you out and never said no to the deletion: a later mail of theirs still counts."""
    return request['state'] == 'wont_delete' and bool((request.get('before_refusal') or {}).get('unsaid'))


def silent(request):
    """Whether it is under "Refused to Delete" because they never answered or finished, not because they said no. Such a
    broker may still write: its mail is looked for, and brings the request back."""
    return request['state'] == 'wont_delete' and bool((request.get('before_refusal') or {}).get('silent'))


def form_went_in(request, at=0):
    """Their time to answer starts: 14 days after a reminder, else what the law gives. `at`: when the form was sent in."""
    at = at or clock.now()
    days = SILENCE_DAYS if request.get('reminded') else laws.DEADLINE_DAYS[request['law']]
    request.update(sent_at=request.get('sent_at') or at, due_at=at + days * clock.DAY, **({'reminded': at} if request.get('reminded') else {}))


def leave_portal_code(request):
    """A code to get into their portal is used, or no use any more: the request goes back to where it was before the code."""
    before = request.pop('before_verify', 'sent')
    if before == 'form':  # there is something to see in their portal, so the form went in
        request['via'] = 'form'
        form_went_in(request)
    request['state'] = 'sent' if before == 'form' else before
    drop_confirm(request)


# What some brokers ask for before they look you up. It would tell them something new about you, so only you decide.
ASKS = {'wants_work': 'your work details, such as a company name or a work email address', 'wants_ad_id': "your phone's advertising ID",
        'wants_street': 'your street address', 'wants_phone': 'your phone number', 'wants_street_phone': 'your street address and phone number'}
# The ones you can answer with a detail you saved and ticked for letters, and which.
CAN_GIVE = {'wants_ad_id': ('ad_id',), 'wants_street': ('street',), 'wants_phone': ('phone',), 'wants_street_phone': ('street', 'phone')}


def given(request):
    """Which of those details this broker was already sent."""
    return {key for answer in request.get('answers') or [] if answer.startswith('gives_') for key in CAN_GIVE['wants_' + answer[6:]]}


def asks_you(request, kind):
    """They can only find you by something you never gave them, or want a detail only you may send: the request waits under Messages to Read for what you decide."""
    request.update(state='message', before_message='sent', message_link='', asks=kind)
    log(request, 'They ask for ' + ASKS[kind] + '. Nothing was sent: you decide.')


def form_waiting(request):
    return request['state'] == 'form' or request['state'] == 'draft' and request.get('via') == 'form'


def dead_addresses(state, request):
    """Every address of this request's broker that a letter bounced from: {address: the day}. One you chose to try again is
    left out until it bounces again."""
    if 'dead_addresses' in request:
        return dict(request['dead_addresses'])
    if not request.get('bounced_to'):
        return {}
    # A request from before they were kept: its log says where each letter went and which bounced.
    log, dead = request.get('log', []), {}
    moves = [re.search(r'Their address changed from (\S+) to (\S+)\.$', line) for line in log]
    first = next((m.group(1) for m in moves if m), '') or str(request['bounced_to'])
    now = first.lower()
    for line, move in zip(log, moves):
        again = re.search(r'Letter written again, to ([^\s@]+@\S+?)\.(?:\s|$)', line)
        if move or again:
            now = (move.group(2) if move else again.group(1)).lower()
            dead.pop(now, None)
        elif re.search(r'\bReply: bounced\.|\bBounced: ', line) and '@' in now:
            dead[now] = line[:10]
    dead.setdefault(str(request['bounced_to']).lower(), '')
    return dead


def dead_address(state, request):
    """The address on record for this request's broker, if a letter to it bounced and nobody has given another since; else ''."""
    email = state['brokers'][request['broker']].get('email') or ''
    return email if email and email.lower() in dead_addresses(state, request) else ''


def better_address(state, request):
    """The address found on their website after a bounce, unless a letter to that one bounced as well."""
    better = request.get('better_address') or ''
    return better if better and better.lower() not in dead_addresses(state, request) else ''


def queue(state, profile, broker, ref, label, subject, body):
    """Put a follow-up email in the queue and write it as a draft file too."""
    state.setdefault('mail', []).append({'ref': ref, 'label': label, 'subject': subject, 'body': body})
    return outbound.write_draft(person.for_broker(profile, broker), broker['email'], subject, body, ref, label)


def clear_mail(state, match, sent=True):
    """Take mail off the queue because it went, or set it aside unsent. Mail set aside never counts: an answer in it is
    not given, a final notice starts no clock, and a reminder may be written again. Mail that went starts its clock now,
    not when it was written: a broker has its days from the reminder or final notice it got (issue 113)."""
    done, kept = [], []
    for item in state.get('mail', []):
        request = state['requests'].get(item['ref'])
        if not match(item):
            kept.append(item)
            continue
        if request and not sent:
            kind = 'final_notice' if item['label'] == 'final-notice' else item['label'].replace('answer-', '', 1)
            request['answers'] = [k for k in request['answers'] if k != kind]
            request.pop({'final_notice': 'notice_due', 'reminder': 'reminded'}.get(kind, ''), None)
        elif request and item['label'] == 'reminder':
            request['reminded'] = clock.now()
        elif request and item['label'] == 'final-notice':
            request['notice_due'] = clock.now() + laws.NOTICE_DAYS * clock.DAY
        if request:
            log(request, mail_label(item['label']).capitalize() + (' sent.' if sent else ' set aside, not sent.'))
        done.append(item['ref'] + ' (' + item['label'] + ')')
    state['mail'] = kept
    return done


def follow_up(state, ref, label, command):
    """The follow-ups waiting to go under a request's reference, or the one LABEL names, as a match for clear_mail. The
    send page shows each as its own email, so when several wait under one reference the label must say which: the
    reference alone would take them all, and an email that did not go would be recorded as sent or set aside."""
    waiting = [item['label'] for item in state.get('mail', []) if item['ref'] == ref]
    if not label and len(waiting) > 1:
        raise errors.Oops(ref + ' has ' + str(len(waiting)) + ' emails waiting: ' + ', '.join(waiting) + '. Nothing was changed. '
                          'Say which one, for example: ' + command + ' ' + ref + ':' + waiting[0])
    return lambda item: item['ref'] == ref and label in ('', item['label'])
