"""Each request from draft to done: writing, sending, chasing, the whole routine, and where things stand."""

import os
import re
import smtplib
import time

from . import addresses, clock, errors, formcheck, formwatch, inbound, keep, laws, mailboxes, outbound, pages, person, records, replies, roster, rounds, storage, templates


def prepare(state, limit=20, match='', forms=False):
    """Write first letters for brokers that have an email address and no request yet. `match` keeps it to
    brokers whose name contains that text. With `forms`, it is the brokers with no email address instead."""
    profile, law = person.need_profile(state), person.law_of(state)
    # A broker that said "done" or "nothing here" is asked again after again_days: they buy the same data again. No law sets the number.
    asked = {key for key, days in days_closed(state).items() if days is None or days < again_days(state)}
    want, made = str(match or '').strip().lower(), []
    for key, broker in sorted(state['brokers'].items(), key=lambda item: item[1]['name'].lower()):
        if len(made) >= limit:
            break
        if key in asked or want not in broker['name'].lower() or not may_ask(state, key, broker, profile['place'], want) or (broker.get('email') or not addresses.form_url(broker) if forms else not broker.get('email')):
            continue
        ref = records.new_ref()
        mine = person.for_broker(profile, broker)
        subject, body = write_letter(mine, broker, law, ref, forms)
        request = {'ref': ref, 'broker': key, 'law': law, 'state': 'draft', 'subject': subject, 'body': body, 'sent_at': 0, 'due_at': 0, 'answers': []}
        request.update({'via': 'form'} if forms else {'draft': outbound.write_draft(mine, broker['email'], subject, body, ref, 'request')})
        records.log(request, 'Form sheet written.' if forms else 'Letter written.')
        if forms:
            as_last_time(state, request)
        state['requests'][ref] = request
        made.append(request)
    return made


def as_last_time(state, request):
    """A form for a broker that finished an earlier request: it keeps the form's address found or given then, and one form
    for each email address where they wanted that. `asked_before` is the day the form tool shows."""
    earlier = [r for r in state['requests'].values() if r['broker'] == request['broker']]
    if not earlier:
        return
    last = max(earlier, key=lambda r: (r['sent_at'], r.get('log') or ['']))
    request.update({k: last[k] for k in ('form_url', 'form_by_you') if last.get(k)},
                   asked_before=clock.day(last['sent_at']) if last['sent_at'] else (last.get('log') or [''])[-1][:10])
    each = rounds.wanted(state['profile']) if last.get('rounds') else []
    if each:
        rounds.start(request, each)
        request['body'] = templates.form_text(rounds.only(state['profile'], request), request['law'], request['ref'])


def days_closed(state):
    """For each broker asked so far, the days since it was, or None while a request to it is open. The days count from what
    last went to them, or from the last line of the log, such as the day you closed it, where nothing ever went."""
    out = {}
    for request in state['requests'].values():
        days = None
        if request['state'] in ('done', 'no_record'):
            at = request['sent_at']
            if not at and request.get('log'):
                at = time.mktime(time.strptime(request['log'][-1][:10], '%Y-%m-%d'))
            days = int((clock.now() - at) // clock.DAY)
        for key in {request['broker'], state['brokers'].get(request['broker'], {}).get('same_as')} - {None}:  # a letter to one copy of a company asks the company
            out[key] = None if days is None or key in out and out[key] is None else min(days, out.get(key, days))
    return out


def again_days(state):
    """How many days after a broker said "done" or "nothing here" it is asked again, by letter or by its form."""
    return state.get('again_days') or AGAIN_DAYS


def set_again_days(state, days):
    if not LEAST_AGAIN <= days <= MOST_AGAIN:
        raise errors.Oops('The days before asking again are a number from ' + str(LEAST_AGAIN) + ' to ' + str(MOST_AGAIN) + '.')
    state['again_days'] = days


def may_ask(state, key, broker, place, want=''):
    """Whether this broker gets first letters at all: not ignored, not a copy, for where you live, and of a class you write to."""
    return not (key in state.get('skip', []) or broker.get('same_as') or key.startswith('app-') or not laws.covers(broker.get('only'), place) or not wanted(state, broker, want))


def could_ask_again(state):
    """The days since each finished broker was last asked, for those a new letter or form can go to: "reask"
    counts from these how many are due."""
    place = (state['profile'] or {}).get('place', '')
    return sorted(days for key, days in days_closed(state).items() if days is not None and key in state['brokers'] and (state['brokers'][key].get('email') or addresses.form_url(state['brokers'][key])) and may_ask(state, key, state['brokers'][key], place))


def wanted(state, broker, want):
    """Whether the person writes to this class of brokers (roster.turned_off): sellers of work contacts (issue #94) are on
    unless they ran "business off", and brokers on no government registry unless they ran "registered on". `want` is the text given to letters --match, lower case, '' if none.
    Naming one in full writes to that one only: a word that merely appears in its name ("data") never opens the class."""
    return not roster.turned_off(state, broker) or want == broker['name'].lower()


def write_letter(profile, broker, law, ref, forms):
    """A first letter, or the text for the broker's own form."""
    if forms:
        return laws.LAW_NAME[law] + ' [' + ref + ']', templates.form_text(profile, law, ref)
    return templates.first_letter(profile, broker, law, ref)


def not_gone_out(request):
    """True for a request whose letter or form text no broker has seen yet, so it can still be written again:
    a first letter or form sheet not sent, or the form waiting after a first letter bounced."""
    return not request['sent_at'] and request['state'] in ('draft', 'form')


def redraft(state):
    """Your details changed (issue #52): every letter and form text that has not gone out is written again from them,
    so no broker is sent an old name, address or law. One for a broker that holds no one from where you live now is dropped."""
    profile, law, done = person.need_profile(state), person.law_of(state), []
    for ref, request in list(state.get('requests', {}).items()):
        broker, forms = state.get('brokers', {}).get(request['broker']), records.form_waiting(request)
        if not broker or not not_gone_out(request):
            continue
        if not laws.covers(broker.get('only'), profile['place']):
            if not request['sent_at']:  # never reached them: thrown away, as forget() does. One that went out keeps its record.
                del state['requests'][ref]
            continue
        mine = rounds.only(person.for_broker(profile, broker), request)
        subject, body = write_letter(mine, broker, law, ref, forms)
        for why in (templates.ID_WALL, templates.NOT_RESIDENT):
            if not forms and why in request['body']:  # it goes by email because of their form, and still says why
                body = templates.with_id_wall(body, ref, why)
        if (subject, body, law) == (request['subject'], request['body'], request['law']):
            continue
        request.update(law=law, subject=subject, body=body, **({} if forms else {'draft': outbound.write_draft(mine, broker['email'], subject, body, ref, 'request')}))
        records.log(request, 'Written again with your new details.')
        done.append(ref)
    return done


def prepare_forms(state, limit=10, match=''):
    """For brokers with no email address: the form you fill in yourself, with everything ready to paste.
    You are the person, so you press submit and you do any CAPTCHA. Nothing is bypassed and nothing is submitted for you."""
    return prepare(state, limit, match, forms=True)


def mark_sent(state, refs):
    """Record what the person sent themselves. A reference stands for what waits to go for that request: its first
    letter or form, or its follow-up; REF:LABEL names one of several follow-ups waiting under it."""
    wanted = list(dict.fromkeys(str(ref).strip().partition(':')[::2] for ref in refs))
    first = lambda ref, label: not label and state['requests'].get(ref, {}).get('state') in ('draft', 'form')
    # Every reference is checked before any is recorded: one that does not say which of its emails went records nothing.
    picks = [(ref, None if first(ref, label) else records.follow_up(state, ref, label, 'sent')) for ref, label in wanted]
    done = []
    for ref, pick in picks:
        request = state['requests'].get(ref)
        if not pick and request and request['state'] in ('draft', 'form'):
            reminder = bool(request.get('reminded'))
            words = ('Reminder form' if reminder else 'Form') + ' submitted' if records.form_waiting(request) else 'Sent'
            if records.form_waiting(request) and not templates.a_letter(request) and state.get('profile'):
                request['body'] = templates.form_message(state['profile'], request)  # what their form was given
            days = SILENCE_DAYS if reminder else laws.DEADLINE_DAYS[request['law']]
            request.update(state='sent', sent_at=request['sent_at'] or clock.now(), due_at=clock.now() + days * clock.DAY, **({'reminded': clock.now()} if reminder else {}))
            records.log(request, words + (' for ' + rounds.place(request) if words != 'Sent' and rounds.place(request) else '') + '. They have until ' + clock.day(request['due_at']) + '.')
            rounds.settle(request)  # the form for your next address comes up
            done.append(ref)
        done += records.clear_mail(state, pick or (lambda item: item['ref'] == ref))
    return done


def held_why():
    return ('An assistant added these companies, so nobody has checked their addresses, and the tool does not send to them on its own. '
            + pages.say('Their letters are on your send page: look at each address and send it yourself, or run "add" with the same name and address to say you have seen it.',
                        'Look at each address. If it is right, add the company yourself with the same name and address ("Add broker" on the dashboard, or "add"), and its letter goes out with the next send.'))


def held(state):
    """Mail waiting for a company an assistant added and the person has not seen: {reference: company}."""
    return {item['ref']: item['broker'] for item in records.unsent(state) if state['brokers'][state['requests'][item['ref']]['broker']].get('unseen')}


def to_send(state, limit=20):
    """What goes out next, in order: follow-ups first, then first letters up to the limit, leaving out the companies
    nobody has checked. Each carries the address it goes from."""
    profile = person.need_profile(state)
    # One that was refused goes last, so it never takes the place of one that was not tried.
    was_refused = lambda item: bool(state['requests'][item['ref']].get('send_refused'))
    items = sorted((i for i in records.unsent(state) if i['ref'] not in held(state)), key=was_refused)
    items = sorted([i for i in items if i['label'] != 'request'] + [i for i in items if i['label'] == 'request'][:max(0, limit)], key=was_refused)  # a negative limit would slice from the end
    # A follow-up names the letters before it, so mail programs show it in the same conversation.
    before = lambda i: state['requests'][i['ref']].get('sent_ids') or [] if i['label'] != 'request' else []
    return [dict(i, sender=person.for_broker(profile, state['brokers'][state['requests'][i['ref']]['broker']])['email'], follows=before(i)) for i in items]


REFUSED = ' (not sent: '  # marks a result of send_all that did not go out


def record_refused(state, item, why, said='This email was not sent: '):
    """A letter that was not taken, for a reason that is not its address: it still waits, behind the others."""
    request = state['requests'][item['ref']]
    if request.get('send_refused') != why:  # said once, not every day
        records.log(request, said + why)
    request['send_refused'] = why
    storage.save(state)
    return item['ref'] + REFUSED + why + '; it still waits)'


def record_send(state, item, bounced=False):
    """One letter went out (its Message-ID in item['message_id']), or its address was refused. Recorded and saved at
    once, whichever way it was sent. Returns what to list as done."""
    person.need_profile(state)
    done, request = [], state['requests'][item['ref']]
    request.pop('send_refused', None)
    if bounced:  # as a bounce reply: their form if they have one, otherwise the address is dead
        records.clear_mail(state, lambda m: m['ref'] == item['ref'], sent=False)
        if item['label'] != 'answer-partial':  # that one is an extra on a request they already closed: it stays closed
            request['bounced_to'] = item['to']
            request.pop('address_looked', None)
            formcheck.note_bounce(state, request)
            formcheck.after_bounce(state, request)
        records.log(request, 'Bounced: ' + item['to'] + ' does not exist.')
        done.append(item['ref'] + ' (bounced: ' + item['to'] + ' does not exist)')
    else:
        if item.get('message_id'):  # the last few IDs its letters went out with: a bounce that carries one is believed
            request['sent_ids'] = (request.get('sent_ids') or [])[-9:] + [item['message_id']]
        if item['label'] == 'request':
            mark_sent(state, [item['ref']])
            done.append(item['ref'])
        else:
            done.extend(records.clear_mail(state, lambda m: m['ref'] == item['ref'] and m['label'] == item['label']))
    storage.save(state)
    return done


THUNDERBIRD_SENDS = 'Your address sends through Thunderbird: it was asked to send these now (it is started, minimised, if it is closed), and they show as sent here once it has.'


def send_all(state, limit=20, password=None):
    """Send what is waiting: follow-ups first, then first letters, up to the limit. Each one is recorded the moment
    the mail server accepts it and the record is saved, so stopping half way never sends anything twice.
    An address the server refuses is a bounce, as if they had written back, and never holds up the rest. A letter
    refused for another reason still waits, behind the others, and is named in the result with the reason.
    When your address sends through Thunderbird, it sends them now; an add-on before 2.0 is asked to, and this returns
    nothing yet."""
    from . import tbmail
    profile = person.need_profile(state)
    if mailboxes.main_via_thunderbird(state):
        if tbmail.direct(state):
            return tbmail.send(state, limit)
        if to_send(state, limit):
            state['tb_send'] = {'limit': max(0, limit), 'asked_at': int(clock.now()), 'tried': []}
        storage.save(state)
        return []
    items, done, not_taken = to_send(state, limit), [], []

    def accepted(item, bounced=False, refused=''):
        if refused:
            not_taken.append(record_refused(state, item, refused))
        else:
            done.extend(record_send(state, item, bounced))

    try:
        outbound.smtp_send(profile, items, password, accepted)
    except errors.Oops as problem:
        if done or not_taken:
            problem = errors.Oops((str(len(done)) + ' sent and recorded, then it stopped. ' if done else '') + str(problem))
            problem.done = done + not_taken
        raise problem from None
    except (OSError, smtplib.SMTPException) as problem:
        if done:
            raise errors.Oops(str(len(done)) + ' sent and recorded, then it stopped: ' + outbound.explain(problem) + ' Run "send" again for the rest; nothing will be sent twice.')
        if outbound.limited(problem):  # said plainly to the person and to an AI over MCP, not as a raw server code
            raise errors.Oops(outbound.explain(problem)) from None
        raise
    return done + not_taken


def new_address(state, request, address):
    """Before a request goes on by email: the address the person typed becomes the broker's, and with none typed, one that
    already bounced is never written to again. Raises before anything is changed."""
    broker, typed = state['brokers'][request['broker']], str(address or '').strip()
    if not typed:
        dead = records.dead_address(state, request)
        if dead:
            better = records.better_address(state, request)
            raise errors.Oops(broker['name'] + ': ' + dead + ' is dead, as your letter to it bounced. ' + ('Their website gives ' + better + ': use that one' if better else 'Look in their privacy policy for another address')
                              + ', or press "Ignore" if there is no other way to ask them. Nothing changed.')
        return
    found = addresses.clean_email(typed)
    if not found or found != typed.lower():
        raise errors.Oops('That is not an email address: ' + typed[:60])
    if found == person.need_profile(state)['email'].lower():
        raise errors.Oops('That is your own address. Type the broker\'s.')
    if found != broker.get('email', '').lower():
        records.log(request, 'Their address changed from ' + (broker.get('email') or 'none') + ' to ' + found + '.')
        roster.move(broker, found)
    dead = records.dead_addresses(state, request)
    if dead.pop(found, None) is not None:  # you chose to try it again: dead once more only if it bounces once more
        request['dead_addresses'] = dead
    request.pop('better_address', None)
    request.pop('send_refused', None)


WALL_WHY = 'takes requests only through a form that demands an identity document'


def form_demands_id(state, ref, address=''):
    """Their form wants a photo of your ID. Closing the tab is right, and it is not the end: the request goes on
    in writing, and if they still refuse it goes to the regulator. Refusing to hand over ID is not giving up."""
    profile = person.need_profile(state)
    request = state['requests'].get(str(ref or '').strip())
    if not request:
        raise errors.Oops('No request with reference ' + str(ref) + '.')
    if not (records.form_waiting(request) or request.get('via') == 'form'):
        raise errors.Oops('That request is not waiting on a form.')
    broker = state['brokers'][request['broker']]
    if after_wall(state, request, 'wants_id'):
        return second_wall(state, request, 'wants_id')
    new_address(state, request, address)
    profile = person.for_broker(profile, broker)
    records.log(request, 'Their form demands an identity document.')
    if request['sent_at'] and broker.get('email') and not request.get('bounced_to'):
        # They already have the request by email and sent you to the form: answer the demand as any ID demand.
        if request.get('rounds'):  # the letter names every address
            request.pop('via', None)
            rounds.settle(request)
        return replies.read_reply(state, request['ref'], 'Your form requires a government-issued photo ID.')
    result = {'ref': request['ref'], 'broker': broker['name'], 'kind': 'wants_id', 'answer': None}
    if broker.get('email'):
        subject, body = templates.first_letter(profile, broker, request['law'], request['ref'])
        body = templates.with_id_wall(body, request['ref'])
        request.pop('via', None)
        rounds.settle(request)
        request.update(state='draft', subject=subject, body=body, draft=outbound.write_draft(profile, broker['email'], subject, body, request['ref'], 'request'))
        result['meaning'] = 'You did the right thing. Your request now goes to them by email instead, and says why. ' + pages.letter_waits()
        return result
    request['state'] = 'id_wall'
    regulator, how = laws.REGULATOR[request['law']]
    result['meaning'] = ('This broker publishes no email address and its only form demands your ID. ' +
                         ('That is a refusal. Complain to ' + regulator + '. ' + how if regulator else how))
    return result


WALLS = {  # why their form cannot be used: what the log says, and the sentence the letter carries
    'not_resident': ('Their form is only for residents of somewhere else.', templates.NOT_RESIDENT, 'their form is not for you'),
    'form_broken': ('Their form does not work: it would not submit.', templates.FORM_BROKEN, 'their form does not work'),
    'site_blocked': ('Their website blocks you, so their form cannot be reached.', templates.SITE_BLOCKED, 'their website blocks you'),
}


def form_not_for_me(state, ref, address=''):
    """Their form is only for residents of somewhere you do not live: it is not yours to fill in, and ticking "I am a
    California resident" would be untrue. The request goes on in writing instead, as one whose form demanded ID."""
    return form_wall(state, ref, 'not_resident', address)


def form_wall(state, ref, kind, address=''):
    """Their form cannot be used: it is for residents of somewhere else, it does not work, or their site blocks you.
    The request goes on in writing to their privacy address instead, and says why."""
    profile = person.need_profile(state)
    request = state['requests'].get(str(ref or '').strip().lower())
    if not request:
        raise errors.Oops('No request with reference ' + str(ref) + '.')
    if not (records.form_waiting(request) or request.get('via') == 'form'):
        raise errors.Oops('That request is not waiting on a form.')
    broker = state['brokers'][request['broker']]
    line, why, said = WALLS[kind]
    if not broker.get('email') and not str(address or '').strip():
        raise errors.Oops(broker['name'] + ' has no email address on record, and ' + said + '. Find a privacy address on their website and '
                          'use "Write again" with it, or press "Ignore" if there is no other way to ask them. Nothing changed.')
    if after_wall(state, request, kind):
        return second_wall(state, request, kind)
    if kind in request['answers'] and not records.dead_address(state, request):  # a letter that bounced told them nothing
        raise errors.Oops('You already told ' + broker['name'] + ' ' + said + '. Their reply to that is read as usual.')
    new_address(state, request, address)
    profile = person.for_broker(profile, broker)
    result = {'ref': request['ref'], 'broker': broker['name'], 'kind': kind, 'answer': None}
    records.log(request, line)
    request.pop('via', None)  # the form never went in: replies are read as replies to the letter
    rounds.settle(request)
    if request['sent_at'] and not request.get('bounced_to'):
        # They have the request by email and sent you to the form: answer that it cannot be used.
        subject, body = templates.answer_letter(profile, broker, request['law'], request, kind)
        request['answers'].append(kind)
        request['state'] = 'answered'
        draft = records.queue(state, profile, broker, request['ref'], 'answer-' + kind, subject, body)
        result['answer'] = {'to': broker['email'], 'subject': subject, 'body': body, 'draft': draft, 'kind': kind}
        records.log(request, 'Answer written (' + kind + ').')
        result['meaning'] = 'Your answer is written: ' + said + ', so they should act on your letter. ' + pages.letter_waits()
        return result
    subject, body = templates.first_letter(profile, broker, request['law'], request['ref'])
    body = templates.with_id_wall(body, request['ref'], why)
    request['answers'] = [a for a in request['answers'] if a != kind] + [kind]
    request.update(state='draft', subject=subject, body=body, draft=outbound.write_draft(profile, broker['email'], subject, body, request['ref'], 'request'))
    result['meaning'] = 'Your request now goes to them by email instead, to ' + broker['email'] + ', and says ' + said + '. ' + pages.letter_waits()
    return result


def after_wall(state, request, kind, said=''):
    """What saying that their form cannot be used does once they were told: 'other' (their mail links a form for opting out, tried
    once), 'refused', 'unreachable', or '' when it is the first time. After that other form, whatever is wrong with it ends it:
    they may well be one form at two addresses, and nothing here can tell. `said`: a mail of theirs being read now, with its links."""
    told = [k for k in formcheck.FORM_WALLS if k in request['answers']]
    if not records.form_waiting(request) or not told or records.dead_address(state, request):
        return ''
    if request.get('form_tried'):
        return 'refused' if kind in ('not_resident', 'wants_id') or 'not_resident' in told else 'unreachable'
    if kind not in told:
        return ''
    if kind != 'site_blocked' and inbound.opt_out_form(state, request, said):
        return 'other'
    return 'refused' if kind == 'not_resident' else 'unreachable'


def second_wall(state, request, kind, said=''):
    """You told them their form cannot be used, and they sent you to a form again. A third letter would get the same reply."""
    broker, what = state['brokers'][request['broker']], after_wall(state, request, kind, said)
    line = WALLS[kind][0] if kind in WALLS else 'Their form demands an identity document.'
    result = {'ref': request['ref'], 'broker': broker['name'], 'kind': kind, 'answer': None}
    if what == 'other':
        found = inbound.opt_out_form(state, request, said)
        request['form_tried'] = [formcheck.request_form(state, request)]
        for old in ('named_form', 'warned', 'form_check', 'form_by_you'):  # these were about the page it had
            request.pop(old, None)
        request['form_url'] = found
        records.log(request, line + ' Their mail also links a page for opting out, which may be the same form: ' + found)
        result['meaning'] = 'Their emails also link a page for opting out, so Forms opens that one now: ' + found + ' . This may be the same form. If you cannot use it either, say so again.'
        return result
    if what == 'unreachable':
        result['meaning'] = unreachable(state, request['ref'])
        return result
    records.log(request, line + ' You told them, and they sent you to a form again: that counts as refusing twice.')
    records.clear_mail(state, lambda item: item['ref'] == request['ref'], sent=False)
    request.pop('via', None)
    result['meaning'] = 'You already told them, so this counts as refusing twice. If nothing changes in ' + str(laws.NOTICE_DAYS) + ' days, they move to Refused to Delete.'
    replies.refused_twice(state, person.for_broker(state['profile'], broker), broker, request, result, templates.FORM_AGAIN)
    rounds.settle(request)
    return result


def not_listed(state, ref):
    """You searched their site for yourself and found nothing: the request is closed as "they hold nothing", and
    nothing more is sent to them for it. Undo puts it back."""
    request = state['requests'].get(str(ref or '').strip().lower())
    if not request:
        raise errors.Oops('No request with reference ' + str(ref) + '.')
    broker = state['brokers'][request['broker']]
    if request['state'] in ('done', 'no_record'):
        raise errors.Oops(broker['name'] + ': this request is already closed (' + STATE_WORDS[request['state']] + ').')
    records.clear_mail(state, lambda item: item['ref'] == request['ref'], sent=False)
    request.pop('via', None)
    rounds.settle(request)
    records.drop_confirm(request)
    request['state'] = 'no_record'
    records.log(request, 'You searched their site and found no listing of yours: closed.')
    return broker['name'] + ': closed as not holding you. Nothing more goes to them for it. If your listing turns up later, undo this from User log on the dashboard.'


def refuses(state, ref, undo=False, opted_out=False, unsaid=False):
    """They will not delete you, such as a site that serves only states with a privacy law: the request is set aside for good.
    Nothing more is written to them, nothing waits for them and they are not asked again later. With `undo`, the request
    goes back to where it was. `opted_out`: they did opt you out, which the dashboard shows next to the status; `unsaid`:
    and never said no to the deletion."""
    request = state['requests'].get(str(ref or '').strip().lower())
    if not request:
        raise errors.Oops('No request with reference ' + str(ref) + '.')
    name = state['brokers'][request['broker']]['name']
    if undo:
        if request['state'] != 'wont_delete':
            raise errors.Oops(name + ' is not marked as refusing to delete you.')
        before = request.pop('before_refusal', None) or {}
        if before.get('silent'):  # tried again, they get a new reminder and its days
            request.pop('reminded', None)
        request.update(state=before.get('state', 'sent'), due_at=before.get('due_at', 0))
        records.log(request, 'You put this request back: ' + STATE_WORDS[request['state']] + '.')
        rounds.settle(request)
        return name + ': back to where it was (' + STATE_WORDS[request['state']] + ').'
    if request['state'] in ('done', 'no_record', 'wont_delete'):
        raise errors.Oops(name + ': this request is already closed (' + STATE_WORDS[request['state']] + ').')
    records.clear_mail(state, lambda item: item['ref'] == request['ref'], sent=False)
    request['before_refusal'] = {'state': request['state'], 'due_at': request['due_at'], **({'opted_out': True} if opted_out else {}), **({'unsaid': True} if unsaid else {})}
    request.update(state='wont_delete', due_at=0)
    records.log(request, ('They opted you out, and say nothing of deleting you' if unsaid else 'They refuse to delete you' + (', but they opted you out' if opted_out else '')) + ': nothing more is sent to them.')
    return name + ': marked as refusing to delete you. Nothing more goes to them, and nothing waits for them. To try them again later, press Manage.'


def notices_over(state):
    """Brokers that refused twice and let the days of the final notice run out: they are marked as refusing to delete you.
    Once for each notice: one you try again stays where you put it. Returns their names."""
    moved, waiting = [], {item['ref'] for item in state.get('mail', [])}
    for request in state['requests'].values():
        if (request['state'] != 'refused' or not request.get('notice_due') or request['notice_due'] >= clock.now() or request.get('notice_over') == request['notice_due']
                or request['ref'] in waiting or request['broker'] in state.get('skip', [])):  # a notice still waiting to go was not ignored
            continue
        request.update(before_refusal={'state': 'refused', 'due_at': request['due_at']}, notice_over=request['notice_due'], state='wont_delete', due_at=0)
        records.log(request, 'They refused twice' + (' and the days of the final notice are over' if 'final_notice' in request['answers'] else '') + ': marked as refusing to delete you.')
        rounds.settle(request)
        moved.append(state['brokers'][request['broker']]['name'])
    return moved


def silence_over(state):
    """Brokers that stayed quiet for the days after their reminder, or answered without ever finishing: nothing more can
    be sent, so they end under "Refused to Delete" too, where you can complain. A later reply still brings them back
    (see answered_late). Returns their names."""
    moved, queued, now = [], {item['ref'] for item in state.get('mail', [])}, clock.now()
    for request in state['requests'].values():
        if request['state'] not in WAITS or not request.get('reminded') or request['ref'] in queued or request['broker'] in state.get('skip', []):
            continue  # a reminder still waiting to go has not been ignored: nobody has it yet
        wrote = [reply.get('at', 0) for reply in request.get('replies') or () if reply.get('kind') not in keep.NOT_ACTED_ON]
        others = [r for n, r in enumerate(request.get('rounds') or ()) if n != request['round'] and not r.get('extra') and r['state'] not in rounds.CLOSED]
        if (max([request['reminded'], *wrote]) + SILENCE_DAYS * clock.DAY >= now or not request.get('due_at') or request['due_at'] >= now
                or any(r['state'] not in WAITS or not r.get('due_at') or r['due_at'] >= now for r in others)):
            continue
        why = 'They never answered' if request['state'] == 'sent' else 'They did not carry it out'
        request.update(before_refusal={'state': request['state'], 'due_at': request['due_at'], 'silent': True, **({'opted_out': True} if any(r.get('kind') == 'suppressed' for r in request.get('replies') or ()) else {})}, state='wont_delete', due_at=0)
        records.log(request, why + ', even after a reminder: moved to Refused to Delete.')
        rounds.settle(request)
        moved.append(state['brokers'][request['broker']]['name'])
    return moved


def answered_late(request):
    """A broker moved for its silence wrote after all: the request is open again, with new days to finish in."""
    before = request.pop('before_refusal')
    request.update(state=before['state'], due_at=clock.now() + SILENCE_DAYS * clock.DAY)
    records.log(request, 'They wrote after all, so this is open again. They have until ' + clock.day(request['due_at']) + '.')


def unreachable(state, ref, undo=False, by_you=True):
    """No known address or form of theirs works: nothing waits for you here any more, and their website is looked at again
    each month (see formwatch.look_again). `by_you`: you said so, else the inbox check found it. With `undo`, a request you
    marked goes back to where it was."""
    request = state['requests'].get(str(ref or '').strip().lower())
    if not request:
        raise errors.Oops('No request with reference ' + str(ref) + '.')
    broker = state['brokers'][request['broker']]
    name = broker['name']
    if undo:
        if request['state'] != 'unreachable':
            raise errors.Oops(name + ' is not marked as one that cannot be reached.')
        before = request.pop('unreachable', None) or {}
        request.update(state=before.get('state', 'bounced'), due_at=before.get('due_at', 0))
        records.log(request, 'You put this request back: ' + STATE_WORDS[request['state']] + '.')
        rounds.settle(request)
        return name + ': back to where it was (' + STATE_WORDS[request['state']] + ').'
    if request['state'] in ('done', 'no_record', 'wont_delete', 'unreachable'):
        raise errors.Oops(name + ': this request is already closed (' + STATE_WORDS[request['state']] + ').')
    records.clear_mail(state, lambda item: item['ref'] == request['ref'], sent=False)
    request['unreachable'] = {'state': request['state'], 'due_at': request['due_at'], 'by_you': by_you, 'address': broker.get('email') or '', 'looked': clock.now()}
    request.update(state='unreachable', due_at=0)
    records.log(request, ('You said they cannot be reached.' if by_you else 'No known address or form of theirs works, so they cannot be reached.') + ' Their website is looked at again each month.')
    return name + ": marked as can't be reached. Nothing more goes to them, and their website is looked at again each month."


SILENCE_DAYS, AGAIN_DAYS = records.SILENCE_DAYS, 180
WAITS = ('sent', 'acknowledged', 'answered')  # these wait on the broker, with a day to answer by
LEAST_AGAIN, MOST_AGAIN = 30, 730  # sooner, and a broker is asked again before most laws' time to answer the first letter is up


def missing_dates(state):
    """Requests that wait on a broker with no day to answer by would never get a reminder: their form went in without
    "Form Submitted", as their mail to confirm, or a receipt, came first. Each gets its day, counted from when the form
    went in as far as the log says. Returns the brokers' names."""
    found = []
    for request in state['requests'].values():
        waits = [r for r in request.get('rounds') or [] if not r.get('extra')] + [request]
        waits = [r for r in waits if r['state'] in ('sent', 'acknowledged', 'answered') and not r.get('due_at')]
        if not waits or rounds.is_extra(request):
            continue
        days = [line[:10] for line in request.get('log', []) if re.match(r'\d{4}-\d\d-\d\d  (?:Reminder form|Form) submitted\b', line)]
        at = int(time.mktime(time.strptime(days[-1] + ' 12', '%Y-%m-%d %H'))) if days else request.get('sent_at') or clock.now()
        for wait in waits:
            dated = {'law': request['law'], 'sent_at': request.get('sent_at'), **{k: wait[k] for k in ('reminded',) if wait.get(k)}}
            records.form_went_in(dated, min(at, clock.now()))
            wait['due_at'] = dated['due_at']
        request['sent_at'] = request.get('sent_at') or at
        records.log(request, 'They have until ' + clock.day(request['due_at']) + ': no date was set before.')
        found.append(state['brokers'][request['broker']]['name'])
    return found


def chase(state):
    """Reminders for brokers that went quiet, and where to complain about the ones that refuse or never answered."""
    notices_over(state)
    silence_over(state)
    missing_dates(state)
    profile, out, skipped = person.need_profile(state), {'reminders': [], 'complaints': []}, set(state.get('skip', []))
    for request in [r for r in state['requests'].values() if r['broker'] not in skipped]:  # a broker you skip is never written to
        broker, waiting = state['brokers'][request['broker']], request['state'] in ('sent', 'acknowledged', 'answered')
        if waiting and request['due_at'] and request['due_at'] < clock.now() and not request.get('reminded'):
            write = lambda form=False: templates.reminder_letter(person.for_broker(profile, broker), broker, request['law'], request, form)
            subject, body = write()
            if broker.get('email') and not (request['state'] == 'sent' and request.get('via') == 'form' and formcheck.known_form(state, request) and not formcheck.unusable_form(request)):
                request['reminded'] = clock.now()
                records.log(request, 'Reminder written.')
                out['reminders'].append({'ref': request['ref'], 'broker': broker['name'], 'to': broker['email'], 'subject': subject, 'body': body,
                                         'draft': records.queue(state, profile, broker, request['ref'], 'reminder', subject, body)})
            elif formcheck.request_form(state, request):  # they take requests by form: you look there again, as it may be done without a word
                body = write(form=True)[1]
                request.update(state='form', via='form', body=body, reminded=clock.now())
                records.log(request, 'Reminder placed ' + pages.forms_place() + '.')
                out['reminders'].append({'ref': request['ref'], 'broker': broker['name'], 'form': formcheck.request_form(state, request), 'body': body})
    out['complaints'] = complaints(state)
    return out


def complaints(state):
    """The brokers you can complain about, with why, where and what to include. Reading only: nothing is written or filed."""
    out, skipped, queued = [], set(state.get('skip', [])), {item['ref'] for item in state.get('mail', [])}
    for request in [r for r in state['requests'].values() if r['broker'] not in skipped]:
        broker = state['brokers'][request['broker']]
        if request['ref'] in queued:  # a reminder or notice still waiting to go has not been ignored: nobody has it yet (issue 113)
            continue
        if not laws.has_law(request) and request['state'] == 'wont_delete' and (request.get('before_refusal') or {}).get('opted_out'):
            continue  # no law in your area makes them do more than that
        regulator, how = laws.REGULATOR[request['law']]
        quiet = ('never answered' if (request.get('before_refusal') or {}).get('state') == 'sent' else 'did not carry it out') + ', even after a reminder'
        why = (quiet if records.silent(request) else 'refused twice and ignored the final notice' if 'final_notice' in request['answers'] and request.get('notice_due', 0) < clock.now() and request['state'] not in ('done', 'no_record') else 'refuses to delete you' if request['state'] == 'wont_delete' else
               WALL_WHY if request['state'] == 'id_wall' else '')
        if why and regulator:
            out.append({'ref': request['ref'], 'broker': broker['name'], 'why': why, 'regulator': regulator, 'how': how,
                                      'include': 'A screenshot of the form demanding the document, and the address of that page.' if why == WALL_WHY else
                                      'What they told you, such as a screenshot of the page or their email.' if not request.get('sent_at') else
                                      'Your original request (' + clock.day(request['sent_at']) + '), anything the broker wrote back, and your reminder or final notice.'})
    return out


def routine(state, limit=20, send=False, read=False):
    """Everything that needs no decision from you, in one go: refresh the broker list, write the next letters,
    write reminders for brokers that are late, rebuild your pages, and send if you asked for that. Safe to run
    as often as you like and built to be put on a schedule; it never writes to the same broker twice."""
    from . import tbmail
    person.need_profile(state)
    done = {'new_brokers': 0, 'letters_written': 0, 'forms_waiting': 0, 'reminders_written': 0, 'complaints_ready': 0, 'sent': [], 'notes': []}
    try:
        loaded = roster.load_brokers(state) if roster.auto_lists(state) or roster.no_list(state) else {'new': 0}
        done['new_brokers'] = loaded['new']
        if loaded.get('pulled'):
            done['notes'].append(loaded['pulled'])
    except Exception as problem:  # the list you already have is still good
        done['notes'].append('The broker list was not refreshed: ' + (str(problem) or type(problem).__name__)[:120])
    done['letters_written'] = len(prepare(state, limit))
    prepare_forms(state, limit)
    if read:
        try:
            missing = []
            done['replies_read'] = len(inbound.inbox(state, missing=missing)) + (tbmail.background_replies(state) if tbmail.direct(state) else 0)
            done['notes'].append(inbound.replies_line(done['replies_read']))
            done['notes'] += [item['broker'] + ': the request form inside their privacy policy is now ' + pages.forms_place() + '.' for item in formcheck.find_forms_in_policies(state)]
            done['notes'] += formwatch.look_ahead(state)
            done['notes'] += tbmail.problems()
            if missing:
                done['notes'].append(inbound.MISSING_FOLDERS + ', '.join(missing))
        except Exception as problem:  # whatever went wrong there, the rest of the run still happens
            done['notes'].append('Your mailbox was not read: ' + (str(problem) or type(problem).__name__)[:200])
    chased = chase(state)
    done['forms_waiting'] = sum(1 for r in state['requests'].values() if records.form_waiting(r))
    done['reminders_written'], done['complaints_ready'] = len(chased['reminders']), len(chased['complaints'])
    done['waiting_to_send'], done['send_page'], done['forms_page'] = len(records.unsent(state)), pages.send_page(state), pages.forms_page(state)
    if send:
        if mailboxes.main_via_thunderbird(state) and tbmail.direct(state):
            try:
                done['sent'] = send_all(state, max(limit, 20))
            except errors.Oops as problem:  # Thunderbird closed or refused: the rest of the run still counts
                done['sent'] = getattr(problem, 'done', [])
                done['notes'].append(str(problem))
            done['waiting_to_send'] = len(records.unsent(state))
        elif mailboxes.main_via_thunderbird(state):
            send_all(state, max(limit, 20))
            if done['waiting_to_send']:
                done['notes'].append(THUNDERBIRD_SENDS)
        elif not os.environ.get('FDB_SMTP_PASS'):
            done['notes'].append('Nothing was sent: set FDB_SMTP_PASS to your app password to send on a schedule' + pages.say(', or open the send page.', '.'))
        else:
            try:
                done['sent'] = send_all(state, max(limit, 20))  # letters already waiting go out whatever today's limit for new ones
            except errors.Oops as problem:
                if not hasattr(problem, 'done'):
                    raise
                done['sent'] = problem.done
                done['notes'].append(str(problem))
            done['waiting_to_send'] = len(records.unsent(state))
    return done


def email_confirmed(state, ref):
    """You opened the broker's "confirm your email" link: the request waits on them again."""
    request = state['requests'].get(str(ref or '').strip().lower())
    if not request:
        raise errors.Oops('No request with reference ' + str(ref) + '.')
    if request['state'] != 'verify_email':
        raise errors.Oops('That request is not waiting for you to confirm your email (it is: ' + STATE_WORDS.get(request['state'], request['state']) + ').')
    if request.get('verify_access'):
        records.leave_portal_code(request)
        records.log(request, 'You used their access code.')
        rounds.settle(request)
        return state['brokers'][request['broker']]['name'] + ': recorded. ' + ('It is back under Messages to Read: say what their message said.' if request['state'] == 'message' else 'It is back where it was: ' + STATE_WORDS.get(request['state'], request['state']) + '.')
    # Back to what it was doing: "they said received" or "you answered their excuse" stays so. A request waiting on
    # its form has had the form sent in (their confirmation mail says so), so it now waits on them.
    before = request.pop('before_verify', 'sent')
    request['state'] = before if before in ('acknowledged', 'answered', 'message') else 'sent'
    records.drop_confirm(request)
    if before == 'form':
        request['via'] = 'form'
        records.form_went_in(request)
        records.log(request, 'Form submitted (they asked you to confirm your email). They have until ' + clock.day(request['due_at']) + '.')
    records.log(request, 'You confirmed your email with them' + (' for ' + rounds.place(request) if rounds.place(request) else '') + '.')
    rounds.settle(request)
    if records.form_waiting(request):
        return state['brokers'][request['broker']]['name'] + ': recorded. Next is their form for ' + rounds.place(request) + ': it is ' + pages.forms_place() + '.'
    return state['brokers'][request['broker']]['name'] + ': recorded. It waits on them again; their reply is read as usual.'


def page_deleted(state, ref):
    """Their page said your data is deleted, right after you sent in their form or confirmed your email: that step counts as
    done too, and the request closes. No email has to say so."""
    request = state['requests'].get(str(ref or '').strip().lower())
    if not request:
        raise errors.Oops('No request with reference ' + str(ref) + '.')
    by_form = records.form_waiting(request)
    if not by_form and request['state'] != 'verify_email':
        raise errors.Oops('That request is not waiting for its form or for you to confirm your email (it is: ' + STATE_WORDS.get(request['state'], request['state']) + ').')
    where = ' for ' + rounds.place(request) if rounds.place(request) else ''
    if by_form:
        if not templates.a_letter(request) and state.get('profile'):
            request['body'] = templates.form_message(state['profile'], request)  # what their form was given
        records.log(request, ('Reminder form' if request.get('reminded') else 'Form') + ' submitted' + where + '.')
    else:
        if request.get('before_verify') == 'form':
            records.log(request, 'Form submitted (they asked you to confirm your email).')
        records.log(request, 'You used their access code.' if request.get('verify_access') else 'You confirmed your email with them' + where + '.')
        by_form = request.get('before_verify') == 'form'
    records.clear_mail(state, lambda item: item['ref'] == request['ref'], sent=False)
    records.drop_confirm(request)
    for old in ('before_verify', 'before_message', 'message_link', 'log_in', 'asks'):
        request.pop(old, None)
    request.update(state='done', by_page=True, sent_at=request['sent_at'] or clock.now(), due_at=request.get('due_at') or clock.now() + laws.DEADLINE_DAYS[request['law']] * clock.DAY,
                   **({'via': 'form'} if by_form else {}))
    records.log(request, 'Data deleted: their page said so' + where + '.')
    return after_round(request, state['brokers'][request['broker']]['name'] + ': recorded, their page says your data is deleted.')


MESSAGE_SAID = {'done': 'your data is deleted', 'no_record': 'they hold nothing on you', 'refuses': 'they refuse to delete you', 'optedout': 'they refuse to delete you, but they opted you out',
                'answered': 'they asked you something, and you answered', 'waiting': 'they are still working on it', 'closed': 'they closed the request, and you ask again',
                'each': 'they want one form for each email address', 'no': 'they ask for something you will not give them',
                'send': 'they ask for a detail you saved, and you send it'}
SAY_NO = {'wants_work': 'no_work', 'wants_ad_id': 'no_ad_id', 'wants_street': 'wants_details', 'wants_phone': 'wants_details', 'wants_street_phone': 'wants_details'}  # what they ask for, and the letter that says no


def ask_again(state, ref):
    """Start a request over, such as one they closed while they waited for your answer: their form goes back on your list
    to fill in again, or, when you wrote to them or their form does not work, your letter is written again."""
    request = state['requests'].get(str(ref or '').strip().lower())
    if not request:
        raise errors.Oops('No request with reference ' + str(ref) + '.')
    name = state['brokers'][request['broker']]['name']
    if request['broker'] in state.get('skip', []):
        raise errors.Oops('You ignore ' + name + '. Unignore it first.')
    if request['state'] in ('done', 'no_record'):
        raise errors.Oops(name + ' already answered this request (' + STATE_WORDS[request['state']] + '). Nothing was changed.')
    if records.form_waiting(request):
        raise errors.Oops(name + ': its form is already ' + pages.forms_place() + '.')
    if request.get('via') != 'form' or not formcheck.known_form(state, request) or formcheck.unusable_form(request):
        return write_again(state, ref)
    records.clear_mail(state, lambda item: item['ref'] == request['ref'], sent=False)
    records.drop_confirm(request)
    for old in ('before_verify', 'message_link', 'before_message', 'log_in', 'asks', 'before_refusal', 'unreachable', 'reminded', 'their_ref'):
        request.pop(old, None)
    request.update(state='form', via='form', due_at=0, body=templates.form_text(person.need_profile(state), request['law'], request['ref']))
    records.log(request, 'You ask them again: their form is to be filled in once more.')
    rounds.settle(request)
    return name + ': its form is ' + pages.forms_place() + ' again. Their time to answer starts again when you submit it.'


def message_read(state, ref, said):
    """You read the message in their portal and say what it was (a key of MESSAGE_SAID): the request goes where that puts it.
    A later message brings it back to Messages to Read."""
    request = state['requests'].get(str(ref or '').strip().lower())
    if not request:
        raise errors.Oops('No request with reference ' + str(ref) + '.')
    if said not in MESSAGE_SAID:
        raise errors.Oops('Say what the message said: ' + ', '.join(MESSAGE_SAID) + '.')
    if request['state'] != 'message':
        raise errors.Oops('That request has no message waiting to be read (it is: ' + STATE_WORDS.get(request['state'], request['state']) + ').')
    name = state['brokers'][request['broker']]['name']
    if said == 'no':
        return say_no(state, request)
    if said == 'send':
        return send_it(state, request)
    if said == 'closed':
        done = ask_again(state, ref)
        records.log(request, 'They closed the request before.')
        return done
    if said == 'each':
        return each_email(state, ref)
    records.log(request, 'You read their message: ' + MESSAGE_SAID[said] + '.')
    before = request.pop('before_message', 'sent')
    if request.pop('asks', None):  # you answered them yourself: a new wait, with a reminder of its own
        request.pop('reminded', None)
    request.pop('log_in', None)
    request.pop('message_link', None)
    if said in ('done', 'no_record'):
        records.clear_mail(state, lambda item: item['ref'] == request['ref'], sent=False)
        records.drop_confirm(request)
        request.pop('before_verify', None)
        request['state'] = said
        return after_round(request, name + ': recorded, ' + MESSAGE_SAID[said] + '.')
    request['state'] = 'acknowledged' if said == 'waiting' and before != 'verify_email' else before if before in ('acknowledged', 'answered', 'verify_email', 'refused') else 'sent'
    if said in ('refuses', 'optedout'):
        return refuses(state, ref, opted_out=said == 'optedout')
    request['sent_at'] = request['sent_at'] or clock.now()
    if request['state'] != 'refused':
        request['due_at'] = max(request['due_at'] or 0, clock.now() + SILENCE_DAYS * clock.DAY)  # they are talking to you: not late yet
    rounds.settle(request)
    return name + ': recorded, ' + MESSAGE_SAID[said] + '. It waits on them again; a new message brings it back.'


def can_say_no(state, request):
    """Whether a letter can say no to what they ask: once, and only where they have an email address."""
    asks = request.get('asks')
    return bool(SAY_NO.get(asks)) and SAY_NO[asks] not in request['answers'] and not records.given(request) & set(records.CAN_GIVE.get(asks, ())) and bool(state['brokers'][request['broker']].get('email'))


def can_send(state, request):
    """What of the details they ask for you can send them, such as ['street', 'phone']: the ones you saved, ticked for
    letters, and did not send them yet."""
    mine = person.used_in(state.get('profile') or {}, 'letters') if state['brokers'][request['broker']].get('email') else {}
    return [key for key in records.CAN_GIVE.get(request.get('asks'), ()) if mine.get(key) and key not in records.given(request)]


def send_it(state, request):
    """They ask for your street address, phone number or advertising ID, and you chose to give it to this one."""
    keys = can_send(state, request)
    if not keys:
        raise errors.Oops('Such a detail goes only to a broker that asked for it by email, once, and only when you saved it and ticked it for letters in Your info and Settings. Nothing changed.')
    words = ' and '.join(person.ONLY_WHEN_ASKED[key] for key in keys)
    answer_asked(state, request, 'gives_' + '_'.join(keys), 'You chose to send them your ' + words + '.')
    return state['brokers'][request['broker']]['name'] + ': your answer is written. It gives them your ' + words + ', only to find and delete your records. ' + pages.letter_waits()


def say_no(state, request):
    """They ask for something new about you, and you will not give it: a letter says so, and asks them to search with what
    they have. Then the request waits on them like any other."""
    broker, asked = state['brokers'][request['broker']], request.get('asks')
    if not asked:
        raise errors.Oops(broker['name'] + ' did not ask for anything you can say no to here. Nothing changed.')
    if not can_say_no(state, request):
        raise errors.Oops(('You already told ' + broker['name'] + ' no. If they will not go on without it, press "They refuse".' if SAY_NO[asked] in request['answers'] else
                           broker['name'] + ' has no email address on record to write to.') + ' Nothing changed.')
    answer_asked(state, request, SAY_NO[asked], address=asked == 'wants_street', said='You said no to what they ask for: ' + records.ASKS[asked] + '.')
    return broker['name'] + ': your answer is written. It says no, and asks them to search with the details they have. ' + pages.letter_waits()


def answer_asked(state, request, kind, said, address=False):
    """Write your answer to what they asked for. Then the request waits on them like any other."""
    broker = state['brokers'][request['broker']]
    profile = person.for_broker(person.need_profile(state), broker)
    records.log(request, said)
    for old in ('asks', 'before_message', 'message_link', 'reminded'):
        request.pop(old, None)
    subject, body = templates.answer_letter(profile, broker, request['law'], request, kind, address=address)
    request['answers'].append(kind)
    request.update(state='answered', due_at=max(request['due_at'] or 0, clock.now() + SILENCE_DAYS * clock.DAY))
    records.queue(state, profile, broker, request['ref'], 'answer-' + kind, subject, body)
    records.log(request, 'Answer written (' + kind + ').')
    rounds.settle(request)


def after_round(request, said):
    """What to say once one address has its answer: whether the request is over, or which form or wait is next."""
    if not request.get('rounds'):
        return said + ' The request is closed.'
    rounds.settle(request)
    over, count = rounds.closed(request)
    if over == count:
        return said + ' All ' + str(count) + ' of your email addresses have an answer, so the request is closed.'
    return said + ' ' + str(over) + ' of ' + str(count) + ' email addresses have an answer; the request stays open for the rest.'


def why_not_each(state, request):
    """Why their form cannot be filled in once for each of your addresses, or ''."""
    if request['state'] in ('done', 'no_record'):
        return 'this request is already closed (' + STATE_WORDS[request['state']] + ')'
    if request.get('rounds'):
        return 'its form is already being filled in once for each of your email addresses'
    if not formcheck.request_form(state, request) or formcheck.unusable_form(request):
        return 'no form of theirs that you can use is known'
    if not rounds.wanted(person.need_profile(state)):
        return 'your details have no email address for forms'
    if rounds.wanted(state['profile']) == [state['profile']['email'].lower()] and form_went_in(request):
        return 'you have given only one email address, and its form already went in'
    return ''


def form_went_in(request):
    return request['state'] != 'form' and any(re.search(r'\bform submitted\b', line, re.I) for line in request['log'])


def each_email(state, ref):
    """They want one form per email address: their form goes back on your list, once for each address brokers know you by."""
    request = state['requests'].get(str(ref or '').strip().lower())
    if not request:
        raise errors.Oops('No request with reference ' + str(ref) + '.')
    name = state['brokers'][request['broker']]['name']
    if request['broker'] in state.get('skip', []):
        raise errors.Oops('You ignore ' + name + '. Unignore it first.')
    why = why_not_each(state, request)
    if why:
        raise errors.Oops(name + ': ' + why + '. Nothing was changed.')
    records.clear_mail(state, lambda item: item['ref'] == request['ref'], sent=False)
    mine, main = rounds.wanted(state['profile']), state['profile']['email'].lower()
    rounds.start(request, mine, already=main if form_went_in(request) else '')
    request['body'] = templates.form_text(rounds.only(state['profile'], request), request['law'], request['ref'])
    left = sum(r['state'] == 'form' for r in request['rounds'])
    records.log(request, 'They want one form for each email address: ' + str(left) + ' to fill in.')
    return name + ': its form is ' + pages.forms_place() + ', ' + str(left) + (' times, once for each of your email addresses.' if left != 1 else ' time, for your other email address.' if len(mine) > 1 else ' time, for the email address brokers know you by.')


def after_each_email(state, request):
    """The same, when their reply says so: what to tell you."""
    if request['broker'] in state.get('skip', []) or why_not_each(state, request):
        return 'Nothing was changed: ' + (why_not_each(state, request) or 'you ignore them') + '.'
    each_email(state, request['ref'])
    return 'Their form is ' + pages.forms_place() + ', one address at a time.'


def code_ran_out(request):
    """Whether the time a broker gave for its code has passed since the email came."""
    lasts = re.fullmatch(r'(\d+) (minute|hour|day)s?', (request.get('verify_code') or ['', ''])[1])
    came = next((r.get('at') for r in reversed(request.get('replies') or []) if r.get('kind') == 'click_link'), 0)
    return bool(lasts and came and clock.now() > came + int(lasts.group(1)) * {'minute': 60, 'hour': 3600, 'day': clock.DAY}[lasts.group(2)])


def portal_codes_over(state):
    """Access codes for a portal that ran out: each request goes back to where it was. You can ask for a new code there."""
    names = []
    for request in state['requests'].values():
        if request['state'] == 'verify_email' and request.get('verify_access') and code_ran_out(request):
            records.leave_portal_code(request)
            records.log(request, 'Their access code ran out.')
            rounds.settle(request)
            names.append(state['brokers'][request['broker']]['name'] + ': the access code for their portal has run out. Open their portal and ask it for a new one, then check your inbox.')
    return names


def link_expired(state, ref):
    """The "confirm your email" link expired or does not work, so ask again: the form goes back on your list if that is
    how you asked, else the letter is written again. Either way they send a new link."""
    request = state['requests'].get(str(ref or '').strip().lower())
    if not request:
        raise errors.Oops('No request with reference ' + str(ref) + '.')
    if request['state'] != 'verify_email':
        raise errors.Oops('That request is not waiting for you to confirm your email (it is: ' + STATE_WORDS.get(request['state'], request['state']) + ').')
    if request.get('verify_access'):
        records.leave_portal_code(request)
        records.log(request, 'Their access code ran out or did not work.')
        rounds.settle(request)
        return state['brokers'][request['broker']]['name'] + ': recorded. Open their portal again and ask it for a new code' + (': it is back under Messages to Read.' if request['state'] == 'message' else '.')
    name, by_form = state['brokers'][request['broker']]['name'], request.get('via') == 'form' or request.get('before_verify') == 'form'
    if by_form and formcheck.request_form(state, request):
        request.update(state='form', via='form')
        said = name + ': its form is ' + pages.forms_place() + ' again. Submit it once more, and they send a new link.'
    else:
        said = write_again(state, ref) + ' They should then send a new link.'
    records.drop_confirm(request)
    request.pop('before_verify', None)
    records.log(request, 'Their confirm link expired or did not work: asking again.')
    rounds.settle(request)
    return said


def write_again(state, ref, address=''):
    """Write a request's deletion letter again, to go out with the next send, to ADDRESS if you give one (it becomes the broker's
    address from now on, so their replies are known too). For a letter that bounced or went to the wrong address.
    It goes with the next send, and their time to answer starts again then."""
    request = state['requests'].get(str(ref or '').strip().lower())
    if not request:
        raise errors.Oops('No request with reference ' + str(ref) + '.')
    broker = state['brokers'][request['broker']]
    if request['broker'] in state.get('skip', []):
        raise errors.Oops('You ignore ' + broker['name'] + '. Unignore it first.')
    if request['state'] in ('done', 'no_record'):
        raise errors.Oops(broker['name'] + ' already answered this request (' + STATE_WORDS[request['state']] + '). Nothing was changed.')
    if request['state'] == 'draft' and request.get('via') != 'form':
        raise errors.Oops(broker['name'] + ': its letter has not gone yet. ' + pages.letter_waits())
    bounced = records.dead_addresses(state, request).get(str(address or '').strip().lower())
    new_address(state, request, address)
    if not broker.get('email'):
        raise errors.Oops(broker['name'] + ' has no email address on record. Type the address to write to.')
    profile = person.for_broker(person.need_profile(state), broker)
    subject, body = write_letter(profile, broker, request['law'], request['ref'], False)
    for kind, why in (('wants_id', templates.ID_WALL), ('not_resident', templates.NOT_RESIDENT), ('form_broken', templates.FORM_BROKEN), ('site_blocked', templates.SITE_BLOCKED)):
        if kind in request['answers'] or kind in request.get('form_walls', []) or why in request['body']:
            body = templates.with_id_wall(body, request['ref'], why)
    for old in ('via', 'better_address', 'before_refusal', 'unreachable', 'message_link', 'before_message', 'log_in', 'asks'):
        request.pop(old, None)
    rounds.settle(request)
    request.update(state='draft', subject=subject, body=body, draft=outbound.write_draft(profile, broker['email'], subject, body, request['ref'], 'request'))
    records.log(request, 'Letter written again, to ' + broker['email'] + '. It goes with the next send; their time to answer starts then.')
    return broker['name'] + ': the letter is ' + pages.say('on your send page', 'written') + ' again, to ' + broker['email'] + '. ' + pages.say('It goes when you press Send.', 'It goes out with the next send.') + (
        '' if bounced is None else ' Your letter to that address bounced' + (' on ' + bounced if bounced else '') + ', so it will probably bounce again.')


STATE_WORDS = {'message': 'they left a message in their portal for you to read', 'verify_email': 'they want you to confirm your email', 'id_wall': 'their only form demands ID', 'form': 'they want their form filled in', 'draft': 'letter written, not sent', 'sent': 'sent, waiting', 'acknowledged': 'they said "received"', 'answered': 'you answered their excuse',
               'answer_waiting': 'answer written, not sent', 'refused': 'refused twice', 'wont_delete': 'they refuse to delete you', 'bounced': 'their address is dead', 'unreachable': 'they cannot be reached', 'done': 'they say deleted', 'no_record': 'they hold nothing'}


def status(state):
    counts, waiting = {}, {item['ref'] for item in state.get('mail', []) if item['label'].startswith('answer-')}
    for request in state['requests'].values():
        # An answer is given when it goes out, not when it is written: until then it waits.
        key = 'answer_waiting' if request['state'] in ('answered', 'done', 'no_record') and request['ref'] in waiting else request['state']
        counts[key] = counts.get(key, 0) + 1
    brokers = state['brokers']
    return {'you': (state['profile'] or {}).get('name', ''), 'brokers_known': len(brokers), 'brokers_with_email': sum(1 for b in brokers.values() if b.get('email')),
            'requests': len(state['requests']), 'by_state': {STATE_WORDS[k]: v for k, v in sorted(counts.items())},
            'overdue': sum(1 for r in state['requests'].values() if r['state'] in ('sent', 'acknowledged', 'answered') and r['due_at'] and r['due_at'] < clock.now()),
            'work_contact_sellers': 'written to' if roster.work_contacts_on(state) else 'not written to (run "business on" to change it)',
            'brokers_on_no_registry': 'not written to (run "registered off" to change it)' if roster.registered_only(state) else 'written to',
            'note':'A sent letter is not a deletion. "Done" means the broker said so.'}


def listing(state, text='', page=1, hide=False, size=50):
    """Every request on one line (issue 115): our reference, when it went, where it stands, the broker's own number for
    it once a reply gave one, and the company. By company, then by when the letter went. `hide` leaves the companies and
    their numbers out, for a list to share: the companies a person wrote to say a lot about that person."""
    want = str(text or '').strip().lower()
    company = lambda r: (state['brokers'].get(r['broker']) or {}).get('name', r['broker'])
    every = sorted(state['requests'].values(), key=lambda r: (company(r).lower(), r.get('sent_at') or 0, r['ref']))
    numbered = {key: n for n, key in enumerate(dict.fromkeys(r['broker'] for r in every), 1)}
    chosen = [r for r in every if want in company(r).lower()]
    pages = max(1, -(-len(chosen) // size))
    page = min(max(1, int(page or 1)), pages)
    rows = [{'ref': r['ref'], 'sent': clock.day(r['sent_at']) if r.get('sent_at') else '', 'state': STATE_WORDS.get(r['state'], r['state']),
             'theirs': ('on record' if r.get('their_ref') else '') if hide else r.get('their_ref', ''),
             'company': 'company ' + str(numbered[r['broker']]) if hide else company(r)} for r in chosen[(page - 1) * size:page * size]]
    return {'requests': len(chosen), 'page': page, 'pages': pages, 'rows': rows}


def set_their_ref(state, ref, number):
    """The broker's own number for a request, given by hand: from a reply read somewhere else, or one the reader missed."""
    request = state['requests'].get(str(ref).strip())
    if not request:
        raise errors.Oops('No request with reference ' + str(ref) + '. "list" shows them all.')
    number = ' '.join(str(number).split())
    if not number or len(number) > 60:
        raise errors.Oops('Give their number as they wrote it, up to 60 characters.')
    request['their_ref'] = number
    records.log(request, 'Their reference, given by hand: ' + number + '.')
    return request


def record_sent(state, refs):
    if refs == ['all']:
        drafts = [r['ref'] for r in state['requests'].values() if r['state'] == 'draft' and r.get('via') != 'form' and state['brokers'][r['broker']].get('email')]
        return mark_sent(state, drafts) + records.clear_mail(state, lambda item: True)
    return mark_sent(state, refs)
