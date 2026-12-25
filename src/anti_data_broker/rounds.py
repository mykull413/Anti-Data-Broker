"""One request, several forms: some brokers want their form filled in once for each of your email addresses.

Each address has its own round: its state, deadline, case number and link to confirm with. The request itself always
holds the fields of the round in front, so everything else reads and changes it as it would any request; `settle` then
puts them away and brings the round to the front that needs you next. The request closes when every round has its answer."""

from . import person

FIELDS = ('state', 'due_at', 'their_ref', 'reminded', 'verify_link', 'verify_more', 'verify_about', 'verify_code', 'verify_opt_out', 'verify_access', 'verify_reply', 'verify_at', 'before_verify', 'log_in', 'asks', 'by_page', 'message_link', 'before_message')
CLOSED = ('done', 'no_record')
WHOLE = ('draft', 'refused', 'wont_delete', 'bounced', 'unreachable', 'id_wall')  # these are about the broker, whatever address it was
# What needs you comes first, then what waits on them, then what is over.
ORDER = {'verify_email': 0, 'message': 1, 'form': 2, 'done': 4, 'no_record': 5}


def wanted(profile):
    """The addresses that each get a form: the ones brokers know you by and that you let forms have."""
    return list(dict.fromkeys(a.lower() for a in person.lookup_emails(person.used_in(profile, 'forms'))))


def start(request, addresses, already=''):
    """Give each address a round, its form still to fill in. `already` is one whose form went in: it only waits."""
    had = {k: request[k] for k in ('due_at', 'their_ref', 'reminded') if k in request}
    for old in (*FIELDS, 'before_refusal', 'unreachable'):
        request.pop(old, None)
    request['rounds'] = [{'email': a, **({**had, 'state': 'sent'} if a == already else {'state': 'form', 'due_at': 0})} for a in addresses]
    request['round'] = 0
    request.update(via='form', **{k: v for k, v in request['rounds'][0].items() if k != 'email'})
    settle(request)


def put_away(request):
    now = request['rounds'][request['round']]
    request['rounds'][request['round']] = {**{k: now[k] for k in ('email', 'extra') if k in now}, **{k: request[k] for k in FIELDS if k in request}}


def bring(request, number):
    put_away(request)
    for old in FIELDS:
        request.pop(old, None)
    request['round'] = number
    request.update({k: v for k, v in request['rounds'][number].items() if k in FIELDS})
    request.setdefault('due_at', 0)


def settle(request):
    """After anything changed the request: bring the round to the front that needs you next."""
    if not request.get('rounds'):
        return
    if request.get('via') != 'form':  # a letter took over, and it names every address
        request.pop('rounds')
        request.pop('round', None)
        return
    if request['state'] in WHOLE:
        return put_away(request)
    if request['rounds'][request['round']].get('extra') and request['state'] == 'form':
        request['state'] = 'sent'  # that address needs no form
    put_away(request)
    turn = lambda r: (ORDER.get(r['state'], 3), 0 if r['state'] in ORDER else r.get('due_at') or 0)  # of those that wait, the first one due
    # An address that has no form of its own only comes up while its mail needs you.
    open_rounds = [n for n, r in enumerate(request['rounds']) if not r.get('extra') or ORDER.get(r['state'], 3) < 2]
    bring(request, min(open_rounds, key=lambda n: (*turn(request['rounds'][n]), n)))


def answered(request, to, text, own):
    """Mail came in: bring the round to the front that it is about, by the address it was sent to, else by the case number
    in it. One of your other addresses, such as the one you write from, gets a place of its own, so that its mail never
    answers for an address it is not about."""
    rounds = request.get('rounds')
    if not rounds or request['state'] in WHOLE:
        return
    put_away(request)
    to, text = str(to or '').lower(), str(text).lower()
    found = next((n for n, r in enumerate(rounds) if to and r['email'] == to), None)
    if found is None:
        found = next((n for n, r in enumerate(rounds) if r.get('their_ref') and r['their_ref'].lower() in text), None)
    if found is None and to in own:
        rounds.append({'email': to, 'extra': True, 'state': 'sent', 'due_at': 0})
        found = len(rounds) - 1
    if found is None:  # pasted in, say: about one whose form went in, not one still to do
        found = next((n for n, r in enumerate(rounds) if r['state'] not in ('form', *CLOSED)), request['round'])
    bring(request, found)


def address(request):
    """The address the request is about right now, or '' when it is about all of them."""
    return request['rounds'][request['round']]['email'] if request.get('rounds') else ''


def is_extra(request):
    """Whether the round in front is an address with no form of its own: it only has mail."""
    return bool(request.get('rounds')) and bool(request['rounds'][request['round']].get('extra'))


def place(request):
    """'email 1 of 2' for the round in front, or ''."""
    real = [r['email'] for r in request.get('rounds') or [] if not r.get('extra')]
    return 'email ' + str(real.index(address(request)) + 1) + ' of ' + str(len(real)) if address(request) in real else ''


def closed(request):
    """(how many addresses have their answer, how many there are)."""
    real = [r for r in request.get('rounds') or [] if not r.get('extra')]
    return sum(r['state'] in CLOSED for r in real), len(real)


def only(profile, request):
    """Your details for the form in front: with a round for each address, that one address and no other."""
    return {**profile, 'email': address(request), 'email2': '', 'reply_only': False} if place(request) else profile
