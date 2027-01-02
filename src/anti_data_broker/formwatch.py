"""Problems found ahead of you, on the broker's own website, each page read once.

- A letter bounced: their privacy policy is read for a privacy address on their own domain, and offered for
  "Write again". It is never used without you.
- A form waits for you: its page is read once for what would stop you. It may be for residents of some states only,
  want an ID document or your phone's advertising ID, or not open at all. The warning shows with the form, with
  the button that deals with it.

Nothing about you is sent: these are plain page reads, as a browser would make, on their own site or their privacy
form service. A page that cannot be read changes nothing, or says only what is certain (the page is gone)."""

import http.client
import re
import urllib.error

from . import addresses, clock, errors, formcheck, inbound, pages, records, replies, timings, tracker

LOOKS = 10  # pages read in one go, at most, for each of the two checks

EMAIL = re.compile(r'(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+')
NOT_FOR_REQUESTS = re.compile(r'^(?:no-?reply|do-?not-?reply|careers?|jobs|hr|recruit\w*|sales|press|media|marketing|abuse|dmca|copyright|webmaster|postmaster|billing|invoices?)[\w.+-]*@', re.IGNORECASE)
UNREADABLE = (errors.Oops, urllib.error.URLError, OSError, ValueError, http.client.HTTPException)


def addresses_on(page, broker, dead=()):
    """The email addresses on one of their pages that are on their own domain, a privacy one first. Never one in `dead`."""
    found = []
    for address in EMAIL.findall(re.sub(r'(?i)mailto:', ' ', page)):
        address = address.lower().rstrip('.')
        if (address in dead or address in found or NOT_FOR_REQUESTS.match(address)
                or formcheck.registered_domain(addresses.email_domain(address)) not in formcheck.their_domains(broker)):
            continue
        found.append(address)
    return sorted(found, key=lambda a: (not re.match(replies.PRIVACY_INBOX, a), found.index(a)))


def pages_to_read(state, request, broker):
    """Where a privacy address would be written: their privacy page, and their form or home page."""
    seen = []
    for url in (addresses.form_url(broker), formcheck.request_form(state, request)):
        if url and url.lower().startswith('https://') and url not in seen and formcheck.form_host_allowed(url, broker):
            seen.append(url)
    return seen


def find_better_addresses(state, read=None, most=LOOKS):
    """For letters that bounced: a privacy address on their own website, kept with the request for "Write again"."""
    found, watch = [], timings.Stopwatch('privacy pages read for a better address')
    read = read or formcheck.read_page
    # Only while the request is stuck (its form waits, or the address is dead) and the dead address is still the one on
    # record: a form that went in, or an address you already changed, needs nothing more.
    stuck = lambda r: r['state'] == 'unreachable' or r.get('bounced_to') and (records.form_waiting(r) or r['state'] == 'bounced') and records.dead_address(state, r)
    for request in [r for r in state['requests'].values() if not r.get('address_looked')
                    and stuck(r) and r['broker'] not in state.get('skip', [])][:most]:
        broker = state['brokers'][request['broker']]
        request['address_looked'] = clock.day(clock.now())
        better, dead = '', {*records.dead_addresses(state, request), (broker.get('email') or '').lower()}
        for url in pages_to_read(state, request, broker):
            try:
                page = str(watch.timed('page from their site', read, url, broker))
                # The address is in their privacy policy, not on the home page, and a form page often gives none.
                if formcheck.home_page(url, broker) or not formcheck.looks_like_policy(url) and not addresses_on(page, broker, dead):
                    policy = formcheck.policy_on_page(page, url, broker)
                    page += str(watch.timed('page from their site', read, policy, broker)) if policy else ''
            except UNREADABLE:
                continue
            better = (addresses_on(page, broker, dead) or [''])[0]
            if better:
                break
        if better and better != (broker.get('email') or '').lower():
            request['better_address'] = better
            if request['state'] == 'unreachable':
                request.pop('unreachable', None)
                request['state'] = 'bounced'
            records.log(request, 'Their website gives ' + better + ' for privacy matters. "Write again" can send your letter there.')
            found.append({'ref': request['ref'], 'broker': broker['name'], 'address': better})
    if watch.steps and read is formcheck.read_page:
        watch.write()
    return found


# What a form page says that would stop you. Each is said cautiously: it is what the page says, read from here.
RESIDENTS_ONLY = re.compile(
    r'\b(?:(?:only|solely|exclusively) (?:available )?(?:to|for) (?:\w+ ){0,3}residents|residents of (?:the )?(?:state of )?[A-Z][a-z]+(?: [A-Z][a-z]+)?(?:,? (?:and|or) [A-Z][a-z]+(?: [A-Z][a-z]+)?)* only'
    r'|this (?:form|portal|page) is (?:only )?(?:for|available to) (?:\w+ ){0,2}residents|must be a (?:\w+ ){0,2}resident|I (?:am|certify (?:that )?I am|confirm (?:that )?I am) a (?:\w+ ){0,2}resident)', re.IGNORECASE)
WANTS_ID = re.compile(r"\b(?:driver'?s licen[sc]e|government[- ]issued (?:photo )?id\w*|state[- ]issued id\w*|photo id\w*|proof of identity|copy of (?:your |a )?(?:id|identification|passport)|upload (?:your |a )?(?:id|identification|passport))\b", re.IGNORECASE)
WANTS_DEVICE = re.compile(r'\b(?:mobile )?(?:device|advertising) (?:id|identifier)s?\b|\b(?:maid|idfa|gaid|aaid)\b', re.IGNORECASE)
WARNINGS = {
    'residents_only': 'Their form seems to be for residents of some states only.',
    'wants_id': 'Their form page mentions an ID document.',
    'wants_device': "Their form asks for your phone's advertising ID.",
    'gone': 'Their form page does not open (it is gone).',
}


def not_a_form(state, request):
    """What to say when the link on record is no form: it opens a page to read, and the form, if any, is a link on it."""
    url = formcheck.request_form(state, request)
    if not url or formcheck.known_form(state, request):
        return ''
    return 'The link on record is their ' + ('privacy policy' if formcheck.looks_like_policy(url) else 'home page') + ', not a form. No form was found on it: look there for a link to one.'


def warnings_on(page):
    text = formcheck.text_of(re.sub(r'(?is)<(script|style)\b.*?</\1\s*>', ' ', page))
    return [kind for kind, pattern in (('residents_only', RESIDENTS_ONLY), ('wants_id', WANTS_ID), ('wants_device', WANTS_DEVICE)) if pattern.search(text)]


def warn_forms(state, read=None, most=LOOKS):
    """Read each form waiting for you once (again when its link changes) and keep what would stop you."""
    found, watch = [], timings.Stopwatch('form pages read for warnings')
    read = read or formcheck.read_page
    for request in [r for r in state['requests'].values() if records.form_waiting(r) and r['broker'] not in state.get('skip', [])
                    and formcheck.request_form(state, r) and not formcheck.last_page(r) and (r.get('warned') or {}).get('url') != formcheck.request_form(state, r)][:most]:
        broker, url = state['brokers'][request['broker']], formcheck.request_form(state, request)
        kinds = []
        try:
            if formcheck.form_host_allowed(url, broker) and not formcheck.looks_like_policy(url) and formcheck.known_form(state, request):  # a policy talks of everyone
                kinds = warnings_on(str(watch.timed('page from their site', read, url, broker)))
        except urllib.error.HTTPError as problem:
            kinds = ['gone'] if problem.code in (404, 410) else []
        except UNREADABLE as problem:  # a name that no longer exists on the internet: the site is gone
            kinds = ['gone'] if 'getaddrinfo' in str(getattr(problem, 'reason', '') or problem) else []
        request['warned'] = {'url': url, 'on': clock.day(clock.now()), 'kinds': kinds}
        if kinds:
            records.log(request, 'Form page read: ' + ' '.join(WARNINGS[k] for k in kinds))
            found.append({'ref': request['ref'], 'broker': broker['name'], 'kinds': kinds})
    if watch.steps and read is formcheck.read_page:
        watch.write()
    return found


LOOK_AGAIN = 30 * clock.DAY


def look_again(state):
    """Brokers that cannot be reached: once a month their website may be read again, for an address or a form it did not
    have. One the broker list has a new address for is offered it at once. Returns those, as {broker, address}."""
    found = []
    for request in state['requests'].values():
        if request['state'] != 'unreachable' or request['broker'] in state.get('skip', []):
            continue
        broker, kept = state['brokers'][request['broker']], request.setdefault('unreachable', {})
        now = (broker.get('email') or '').lower()
        if now and now != str(kept.get('address', '')).lower() and now not in records.dead_addresses(state, request):
            request.pop('unreachable')
            request.update(state='bounced', better_address=now)
            records.log(request, 'The broker list now gives ' + now + '. "Write again" can send your letter there.')
            found.append({'broker': broker['name'], 'address': now})
        elif clock.now() - kept.get('looked', 0) >= LOOK_AGAIN:
            kept['looked'] = clock.now()
            for old in ('address_looked', 'policy_read'):
                request.pop(old, None)
    return found


def out_of_reach(state):
    """Dead addresses with nothing left to try: their website was read for another address, and no form of theirs is known
    or you said it cannot be used. They are marked as can't be reached. Returns the brokers."""
    found = []
    for request in state['requests'].values():
        if (request['state'] == 'bounced' and request.get('address_looked') and records.dead_address(state, request) and not records.better_address(state, request)
                and (not formcheck.known_form(state, request) or formcheck.unusable_form(request)) and request['broker'] not in state.get('skip', [])):
            tracker.unreachable(state, request['ref'], by_you=False)
            found.append(state['brokers'][request['broker']]['name'])
    return found


LEFT_ALONE = {
    'no_record': 'they say they hold nothing on you, so it is marked "No Data".',
    'use_form': 'they take requests only through their form. It is under "Forms" in the dashboard.',
    'wants_ad_id': 'they ask for the advertising ID of your phone. Nothing was sent: decide under "Messages to Read" in the dashboard.',
    'wants_work': 'they ask where you work. Nothing was sent: decide under "Messages to Read" in the dashboard.',
    'log_in': 'they only delete it when you ask from inside your account with them. It is under "Messages to Read" in the dashboard.',
    'received': 'they have your request but have not said that you are deleted yet.',
    'turned_away': 'they refuse to delete you because of the state you live in. It is marked "Refused to Delete", and nothing more is sent to them.',
    'suppressed': 'they only say they opted you out, not that you are deleted, so it is no longer marked "Data Deleted".',
    'refused': 'they refuse to delete you. An answer waits to be sent, or a final notice if they refused before.',
    'new_message': 'they left a message in their portal. It is under "Messages to Read" in the dashboard.',
    'wants_details': 'they want more details about you. Look under "Messages to Read" in the dashboard; if it is not there, an answer that says no waits to be sent.',
    'each_email': 'they want a separate form for each of your email addresses. It is under "Forms" in the dashboard, one address at a time.',
    'click_link': 'their mail has a link to confirm who you are. It is under "Confirmations" in the dashboard.',
}


def look_ahead(state):
    """Both checks, as an inbox check runs them: what to tell you."""
    lines = [item['broker'] + ': the broker list has a new address for them, ' + item['address'] + '. Press "Write again" to send it there.' for item in look_again(state)]
    for item in find_better_addresses(state):
        lines.append(item['broker'] + ': your letter bounced, and their website gives ' + item['address'] + ' for privacy matters. Press "Write again" to send it there.')
    for name in out_of_reach(state):
        lines.append(name + ': no known address or form of theirs works, so it is marked as can\'t be reached. Its website is looked at again each month.')
    lines += tracker.portal_codes_over(state)
    lines += [name + ': it had no date to answer by, so it would never have got a reminder. It has one now.' for name in tracker.missing_dates(state)]
    lines += [name + ': they refused twice and their 7 days are over, so it is marked "Refused to Delete".' for name in tracker.notices_over(state)]
    for name in inbound.read_confirms_again(state):
        lines.append(name + ': their mail sends you to their form, not to a link to confirm. It is ' + pages.forms_place() + '.')
    for name in inbound.read_opt_outs_again(state):
        lines.append(name + ': their mail has a link to click to finish your opt-out. It is under "Confirmations" in the dashboard.')
    for item in inbound.find_confirms(state):
        lines.append(item['broker'] + ': their mail has a ' + item['what'] + ' to confirm with. It is under "Confirmations" in the dashboard.')
    for item in inbound.show_what_they_ask(state) + inbound.read_left_alone_again(state) + inbound.put_right(state):
        said = LEFT_ALONE.get(item['kind'])
        lines += [item['broker'] + ': ' + said] if said else []
    for item in inbound.read_details_again(state):
        lines.append(item['broker'] + ': they take requests only through their form (' + item['form'] + '). It is ' + pages.forms_place() + '.')
    for item in inbound.read_forms_again(state):
        lines.append(item['broker'] + ': their reply names ' + ('their form' if item['form'] else 'a form on another site') + ' (' + (item['form'] or item['named']) + '). It is ' + pages.forms_place() + '.')
    for item in warn_forms(state):
        lines.append(item['broker'] + ': ' + ' '.join(WARNINGS[k] for k in item['kinds']) + ' It is ' + pages.forms_place() + '.')
    lines += [name + ': no answer that settles it, even after a reminder, so it is moved to "Refused to Delete". If they still write, it opens again.' for name in tracker.silence_over(state)]
    return lines
