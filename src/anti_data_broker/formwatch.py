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

from . import addresses, clock, errors, formcheck, inbound, pages, records, replies, timings

LOOKS = 10  # pages read in one go, at most, for each of the two checks

EMAIL = re.compile(r'(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+')
NOT_FOR_REQUESTS = re.compile(r'^(?:no-?reply|do-?not-?reply|careers?|jobs|hr|recruit\w*|sales|press|media|marketing|abuse|dmca|copyright|webmaster|postmaster|billing|invoices?)[\w.+-]*@', re.IGNORECASE)
UNREADABLE = (errors.Oops, urllib.error.URLError, OSError, ValueError, http.client.HTTPException)


def addresses_on(page, broker, dead=''):
    """The email addresses on one of their pages that are on their own domain, a privacy one first. Never the dead one."""
    found = []
    for address in EMAIL.findall(re.sub(r'(?i)mailto:', ' ', page)):
        address = address.lower().rstrip('.')
        if (address == dead.lower() or address in found or NOT_FOR_REQUESTS.match(address)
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
    stuck = lambda r: (records.form_waiting(r) or r['state'] == 'bounced') and records.dead_address(state, r)
    for request in [r for r in state['requests'].values() if r.get('bounced_to') and not r.get('address_looked')
                    and stuck(r) and r['broker'] not in state.get('skip', [])][:most]:
        broker = state['brokers'][request['broker']]
        request['address_looked'] = clock.day(clock.now())
        better = ''
        for url in pages_to_read(state, request, broker):
            try:
                page = str(watch.timed('page from their site', read, url, broker))
                # The address is in their privacy policy, not on the home page, and a form page often gives none.
                if formcheck.home_page(url, broker) or not formcheck.looks_like_policy(url) and not addresses_on(page, broker, request['bounced_to']):
                    policy = formcheck.policy_on_page(page, url, broker)
                    page += str(watch.timed('page from their site', read, policy, broker)) if policy else ''
            except UNREADABLE:
                continue
            better = (addresses_on(page, broker, request['bounced_to']) or [''])[0]
            if better:
                break
        if better and better != (broker.get('email') or '').lower():
            request['better_address'] = better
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
                    and formcheck.request_form(state, r) and (r.get('warned') or {}).get('url') != formcheck.request_form(state, r)][:most]:
        broker, url = state['brokers'][request['broker']], formcheck.request_form(state, request)
        kinds = []
        try:
            if formcheck.form_host_allowed(url, broker) and not formcheck.looks_like_policy(url) and not formcheck.home_page(url, broker):  # a policy talks of everyone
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


def look_ahead(state):
    """Both checks, as an inbox check runs them: what to tell you."""
    lines = []
    for item in find_better_addresses(state):
        lines.append(item['broker'] + ': your letter bounced, and their website gives ' + item['address'] + ' for privacy matters. Press "Write again" to send it there.')
    for name in inbound.read_confirms_again(state):
        lines.append(name + ': their mail sends you to their form, not to a link to confirm. It is ' + pages.forms_place() + '.')
    for name in inbound.read_opt_outs_again(state):
        lines.append(name + ': their mail has a link to click to finish your opt-out. It is under "Confirm Your Email" in the dashboard.')
    for item in inbound.read_forms_again(state):
        lines.append(item['broker'] + ': their reply names ' + ('their form' if item['form'] else 'a form on another site') + ' (' + (item['form'] or item['named']) + '). It is ' + pages.forms_place() + '.')
    for item in warn_forms(state):
        lines.append(item['broker'] + ': ' + ' '.join(WARNINGS[k] for k in item['kinds']) + ' It is ' + pages.forms_place() + '.')
    return lines
