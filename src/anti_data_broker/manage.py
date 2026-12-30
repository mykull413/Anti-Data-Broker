"""Fixing mistakes by hand, under Manage: a request's status, its form and the broker's address. Nothing here sends
anything. Every change is in the request's log and can be undone."""

import re
import urllib.parse

from . import addresses, clock, errors, formcheck, laws, pages, person, records, rounds, templates, tracker

# What you may set by hand. The others need more than a label: a form to fill in, a link to click, a letter to send.
STATUSES = {'sent': 'Sent; Waiting', 'acknowledged': 'Answered; "Received"', 'answered': 'Answered; Gave Excuse', 'done': 'Answered; "Data Deleted"',
            'no_record': 'Answered; "No Data"', 'wont_delete': 'Refused to Delete', 'unreachable': "Can't Be Reached"}
OPEN = ('sent', 'acknowledged', 'answered')  # these wait on the broker, so they have a deadline
SET_ASIDE = {'wont_delete': 'before_refusal', 'unreachable': 'unreachable'}  # these remember where the request was, for "Try them again"


def pick(state, ref):
    request = state['requests'].get(str(ref or '').strip().lower())
    if not request:
        raise errors.Oops('No request with reference ' + str(ref) + '.')
    name = state['brokers'][request['broker']]['name']
    if request['broker'] in state.get('skip', []):
        raise errors.Oops('You ignore ' + name + '. Unignore it first.')
    return request, name


def letter_waits(request):
    return request['state'] == 'draft' and request.get('via') != 'form'


def which(request, address):
    """The rounds a change is for: the one of ADDRESS, or all of them; [None] for a request with no rounds."""
    address = str(address or '').strip().lower()
    if not request.get('rounds'):
        if address:
            raise errors.Oops('This request is about all of your email addresses at once.')
        return [None]
    found = [n for n, r in enumerate(request['rounds']) if not r.get('extra') and address in ('', r['email'])]
    if not found:
        raise errors.Oops('That is not one of the email addresses this request has a form for.')
    return found


def state_of(request, number):
    return request['state'] if number is None or number == request['round'] else request['rounds'][number]['state']


def for_each(request, numbers, change):
    for number in numbers:
        if number is not None:
            rounds.bring(request, number)
        change()
    rounds.settle(request)


def take_back(request):
    """Where a request stood before it was set aside as refusing or out of reach, and otherwise where it stands."""
    kept = request.pop(SET_ASIDE.get(request['state'], ''), None) or {}
    if kept.get('silent'):  # tried again, they get a new reminder and its days
        request.pop('reminded', None)
    return {'state': kept.get('state', 'sent' if request['state'] in SET_ASIDE else request['state']), 'due_at': kept.get('due_at', request.get('due_at', 0))}


def forget_steps(request):
    """A link to confirm with, or a message to read, belonged to the status it had."""
    records.drop_confirm(request)
    for old in ('before_verify', 'message_link', 'before_message', 'log_in', 'asks', 'by_page', 'ad_id', 'work_detail'):
        request.pop(old, None)


def set_status(state, ref, status, address='', fresh=False, keep=False):
    """You say where a request stands. `address`: only for the form of that email address of yours. `fresh`: their time to
    answer starts again now. `keep`: what waits to go to them still goes; otherwise it is set aside. Mail that was read
    before this never changes it back; a later one counts as usual."""
    request, name = pick(state, ref)
    if status not in STATUSES:
        raise errors.Oops('Pick one of: ' + ', '.join(STATUSES) + '.')
    if letter_waits(request) and not request.get('sent_at') and status in OPEN:
        raise errors.Oops(name + ': its letter has not gone yet. If you sent it yourself, press "Mark as Sent". Nothing was changed.')
    aside, numbers = status in SET_ASIDE, which(request, address)
    if aside and address:
        raise errors.Oops(STATUSES[status] + ' is about the broker, not one of your email addresses. Pick all of them.')
    if (request['state'] == status if aside or request['state'] in SET_ASIDE else all(state_of(request, n) == status for n in numbers)) and not (fresh and status in OPEN):
        raise errors.Oops(name + ' already has that status. Nothing was changed.')
    was = tracker.STATE_WORDS.get(state_of(request, numbers[0]), request['state'])
    dropped = [] if keep and not aside else records.clear_mail(state, lambda item: item['ref'] == request['ref'], sent=False)
    unsent = letter_waits(request)
    before = take_back(request)

    def change():
        filled = records.form_waiting(request)
        forget_steps(request)
        request['state'] = status
        if status not in OPEN:
            return
        if filled:
            request['via'] = 'form'
            records.log(request, 'Form submitted, you said.')
        request['sent_at'] = request.get('sent_at') or clock.now()
        days = laws.DEADLINE_DAYS[request['law']] * clock.DAY
        if fresh:
            request.pop('reminded', None)
        request['due_at'] = clock.now() + days if fresh else request.get('due_at') or request['sent_at'] + days

    if aside:
        request[SET_ASIDE[status]] = {**before, **({'by_you': True, 'address': state['brokers'][request['broker']].get('email') or '', 'looked': clock.now()} if status == 'unreachable' else {})}
        request.update(state=status, due_at=0)
        rounds.settle(request)
    else:
        request.update(before)
        for_each(request, numbers, change)
    request['set_at'] = clock.now()
    records.log(request, 'You changed the status' + (' for ' + address.strip().lower() if address else '') + ' to ' + STATUSES[status] + ' (it was: ' + was + ').')
    said = name + ': the status is now ' + STATUSES[status] + '. Nothing was sent to them.'
    if dropped or unsent:
        said += ' What was waiting to go to them is set aside.'
    if status in OPEN and request['state'] in OPEN:
        late = request['due_at'] < clock.now()
        said += ' Their time to answer ' + ('ended on ' if late else 'ends on ') + clock.day(request['due_at']) + '.'
        if late and not request.get('reminded'):
            said += ' The next daily run writes them a reminder. To give them more time, save it again with a new deadline.'
    return said


def back_to_form(state, ref, address=''):
    """Put their form back in Forms, whatever the status is and whatever you said about the form before."""
    request, name = pick(state, ref)
    numbers = which(request, address)
    if not formcheck.request_form(state, request):
        raise errors.Oops(name + ' has no form on record. Save the address of their form first. Nothing was changed.')
    if records.form_waiting(request) and all(state_of(request, n) in ('form', 'draft') for n in numbers):
        raise errors.Oops(name + ': its form is already ' + pages.forms_place() + '.')
    profile = person.need_profile(state)
    records.clear_mail(state, lambda item: item['ref'] == request['ref'], sent=False)
    request.update(take_back(request), via='form')
    request.pop('form_walls', None)
    request['answers'] = [kind for kind in request['answers'] if kind not in (*formcheck.FORM_WALLS, 'wants_id')]

    def change():
        forget_steps(request)
        for old in ('reminded', 'their_ref', 'last_page'):
            request.pop(old, None)
        request.update(state='form', due_at=0)

    for_each(request, numbers, change)
    request.update(body=templates.form_text(rounds.only(profile, request), request['law'], request['ref']), set_at=clock.now())
    records.log(request, 'You put their form back in Forms' + (' for ' + address.strip().lower() if address else '') + '.')
    return name + ': its form is ' + pages.forms_place() + ' again. Their time to answer starts when you submit it.'


def form_link(state, ref, url):
    """The right address of their form, which you found yourself. It stays, whatever their mail or website links."""
    request, name = pick(state, ref)
    found = re.sub(r'^http://', 'https://', addresses.web_address(url), flags=re.IGNORECASE)
    try:
        parsed = urllib.parse.urlsplit(found)
        good = '.' in (parsed.hostname or '') and '@' not in parsed.netloc
    except ValueError:
        good = False
    if not good:
        raise errors.Oops('That is not a web address: ' + str(url)[:60])
    if found == request.get('form_url') and request.get('form_by_you'):
        raise errors.Oops(name + ' already has that form link. Nothing was changed.')
    for old in ('named_form', 'warned', 'form_check', 'policy_read', 'last_page'):  # these were about the page it had
        request.pop(old, None)
    request.update(form_url=found, form_by_you=True)
    records.log(request, 'You gave the address of their form: ' + found + '.')
    return name + ': form link saved. ' + ('Forms opens it from now on.' if records.form_waiting(request) else 'To fill it in, press "Put Back in Forms".')


def new_email(state, ref, address):
    """The broker's right privacy address, without writing to it now."""
    request, name = pick(state, ref)
    broker, typed = state['brokers'][request['broker']], str(address or '').strip()
    if not typed:
        raise errors.Oops('Type their privacy email address.')
    if typed.lower() == (broker.get('email') or '').lower() and not records.dead_address(state, request):
        raise errors.Oops(name + ' already has that address. Nothing was changed.')
    tracker.new_address(state, request, typed)
    return name + ': saved. Letters to them go to ' + broker['email'] + ' from now on.' + (
        ' Nothing was sent. To send your letter there, press "Write Again".' if request['state'] not in ('done', 'no_record') and not letter_waits(request) else '')
