"""What a broker's web form would take from you, read before you fill it in. Fills in nothing."""

import base64
import html
import html.parser
import http.client
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from . import VERSION, addresses, clock, errors, laws, person, records, templates, timings


# Companies that run privacy request forms for many brokers. A link in a broker's reply is kept, and a form page is
# read, only when it is on the broker's own domain or on one of these. Anything else (a click tracker, a link
# shortener, a stranger's site) is left alone.
FORM_HOSTS = ('onetrust.com', 'dporganizer.com', 'datagrail.io', 'ketch.com', 'privacyportal.co', 'transcend.io', 'securiti.ai', 'truyo.com', 'osano.com', 'trustarc.com', 'trustarc.eu', 'trustsuperset.com', 'supersetinbox.com',
              'fmnotify.com', 'trustcenter.to', 'bigidprivacy.cloud', 'bigid.cloud', 'cookiepro.com', 'datasubject.com', 'privacypillar.com', 'saymine.io')
NEXT_LINK = chr(30)  # stands between a mail's text and its links, so the words of one are not read as another's
# Sites a reply may link to that hold no request form of theirs: ad-industry opt-out pages, mail and link checkers, social media.
NO_FORM_THERE = re.compile(r'^https://(?:[\w-]+\.)*(?:networkadvertising\.org|thenai\.org|(?:your|about)ad(?:s|choices)\.\w+|aboutads\.info|globalprivacycontrol\.org|aka\.ms|office\.com|'
                           r'support\.google\.com|google\.com/(?:url|maps)|safelinks\.protection\.outlook\.com|urldefense\.com|linkedin\.com|facebook\.com|instagram\.com|twitter\.com|x\.com|youtube\.com|'
                           r'oag\.ca\.gov|ftc\.gov|\w+\.gov)(?:[/?#:]|$)|unsubscribe|\.(?:png|jpe?g|gif|svg|pdf)(?:$|\?)', re.IGNORECASE)
GOOGLE_FORMS = re.compile(r'https://docs\.google\.com/forms/', re.IGNORECASE)
GOOGLE_FORM_ID = re.compile(r'https://docs\.google\.com/forms/d/(?:e/)?([A-Za-z0-9_-]{10,})', re.IGNORECASE)

# What a field asks for, read from its label. The first match wins, so "Email address" is an email, not an address.
ASKS = [
    # Ahead of the phone number: "Mobile advertising ID" is not one. A box that takes an email address or your request too is that.
    ('advertising ID', r'^(?!.*(?:e-?mail|\bname\b|phone number|request|details|describe|comment|message)).*(?:\b(?:advertis(?:ing|er|ement) ?(?:id|identifier)s?|ad[ -]?ids?|mobile (?:device )?(?:id|identifier)s?|gaid|aaid|idfa|maids?)\b|(?:advertising|mobilead)id(?:entifier)?\b)'),
    ('identity document', r'\b(?:government|passport|driver.?s?.licen[cs]e|national.?id|identity (?:document|card|number)|photo id|id (?:card|document|file)|social security|ssn|uniqueid|sin|in?dentification)\b|nationalid'),
    ('photo of you', r'\b(?:photo|photograph|selfie|picture|image of your face)\b'),
    ('date of birth', r'\b(?:(?:date|year) of birth|birth ?(?:date|year)|birthday|dob)\b|dateofbirth'),
    ('email', r'e-?mail'),
    ('phone number', r'\b(?:phone|telephone|mobile|cell)\b|phonenumber'),
    # These say "address" too, and are not where you live.
    ('IP address', r'\bip(?:v[46])?[ _-]?address(?:es)?\b|\bipv?[46]?\b'),
    ('web address', r'\b(?:web(?:site|page)?|url|site|page|link|internet)[ _-]address(?:es)?\b'),
    ('device address', r'\b(?:mac|device|wallet|bluetooth)[ _-]address(?:es)?\b'),
    ('postal code', r'\b(?:zip|postal(?! address)|post ?code)\b'),
    ('street address', r'\b(?:address1?|street)\b'),
    ('name', r'\bname\b|firstname|lastname'),
    ('city', r'\b(?:city|town|locality)\b'),
    ('country', r'\bcountry\s*(?:/|or|and|&)\s*(?:region|territory)\b|\b(?:region|territory)\s*(?:/|or|and|&)\s*country\b'),  # "Country/Region of residence"
    ('region', r'\b(?:(?<!please )state(?! (?:the|what|which|why|your|any))|province|region|territor(?:y|ies)|county)\b'),  # "please state what..." is a verb
    ('country', r'\bcountry\b'),
]
# What every letter already gives a broker. A form asking for anything else is asking for more than it needs to find you.
LETTER_GIVES = {'name', 'email', 'city', 'region', 'country'}
FORM_CHOICES = ('Multiselect', 'Select', 'TextBlock')


# "Street Address (required if Date of Birth not provided)": the note names another box, not what this one wants.
NOTE_ON_IT = r"\(?\b(?:required|needed|necessary|mandatory|optional|only|leave (?:this )?(?:blank|empty))\b[^().]{0,20}?\b(?:if|when|unless)\b[^)]*\)?"


def without_note(label):
    """A box's label without a note on when it has to be filled in, or as it was when nothing else would be left."""
    left = re.sub(NOTE_ON_IT, ' ', str(label), flags=re.IGNORECASE)
    return left if re.search('[a-z]', left, re.IGNORECASE) else str(label)


def asks_for(label, kind=''):
    """What a question wants from you. A list to pick from only counts when it asks where you live, or for a document or photo."""
    text = ' '.join(without_note(label).lower().split())
    what = next((what for what, pattern in ASKS if re.search(pattern, text)), '')
    if kind == 'File':
        return what if what in ('identity document', 'photo of you') else 'file upload'
    return what if kind not in FORM_CHOICES or what in ('identity document', 'photo of you', 'region', 'country') else ''


def home_page(url, broker):
    """The front page of their main website (example.com/ or www.example.com/index.html). A separate site of theirs,
    such as preferences.example.com/, can be the form itself, so it does not count."""
    def bare(address):
        host = (urllib.parse.urlsplit(address if '//' in address else 'https://' + address).hostname or '').lower()
        return host[4:] if host.startswith('www.') else host
    parsed = urllib.parse.urlsplit(str(url))
    main = bare(str(broker.get('website') or '')) or registered_domain(bare(str(url)))
    return parsed.path.strip('/').lower() in ('', 'index.html', 'index.htm', 'index.php', 'home') and not parsed.query and bare(str(url)) == main


# Help-desk services where each company has an address of its own (broker.zendesk.com): what stands in front says whose it is.
HELPDESKS = ('zendesk.com', 'freshdesk.com', 'zohodesk.com', 'helpscoutapp.com', 'gorgias.help', 'kayako.com', 'happyfox.com', 'helpshift.com')


def registered_domain(host):
    parts = str(host).lower().strip('.').split('.')
    if len(parts) > 2 and '.'.join(parts[-2:]) in HELPDESKS:
        return '.'.join(parts[-3:])
    return '.'.join(parts[-3:] if len(parts) > 2 and len(parts[-1]) == 2 and parts[-2] in ('co', 'com', 'org', 'net', 'gov', 'ac') else parts[-2:])


def google_form(url):
    """Which Google Form a link opens, or nothing."""
    found = GOOGLE_FORM_ID.match(str(url or '').strip())
    return found.group(1) if found else ''


SITES_CUT = 300  # a registry cuts a longer list of websites off here, in the middle of a name


def listed_sites(broker):
    """The web addresses in a record that lists several ("www.acme.example; www.acmedata.example"). A name that was cut off is left out."""
    said = str(broker.get('website') or '').strip()
    parts = [part for part in re.split(r'[;,\s]+', said) if part]
    if len(parts) < 2:
        return []
    sites = [addresses.web_address(part) for part in (parts[:-1] if len(said) >= SITES_CUT else parts)]
    return [site for site in sites if re.search(r'\w\.[a-z]{2,}$', urllib.parse.urlsplit(site).hostname or '')]


def their_domains(broker):
    """The broker's own domains: its mail domain, the sites in its record, all of them, and those the list adds ("domains"). A Google Form in its record does not make
    all of google.com theirs."""
    sites = [addresses.web_address(broker.get(k)) for k in ('website', 'rights_url')] + listed_sites(broker)
    return ({registered_domain(addresses.email_domain(broker.get('email')))} | {registered_domain(urllib.parse.urlsplit(site).hostname or '') for site in sites if not GOOGLE_FORMS.match(site)} | set(broker.get('domains') or ())) - {''}


def form_host_allowed(url, broker, vouched=''):
    """A form page we may read: https, and on the broker's own domain or a known privacy form service. Anyone can make
    a Google Form, so one counts only when it is the very form the broker's record names, or the one `vouched` for:
    where their own site sent us, or a form the person gave us to read themselves."""
    parsed = urllib.parse.urlsplit(str(url))
    host = (parsed.hostname or '').lower()
    # A browser reads "\" as "/", and what stands before "@" as a sign-in name: https://elsewhere.example\@broker.example/
    # opens elsewhere.example while its host reads as the broker's. Neither belongs in a form's address.
    if parsed.scheme != 'https' or not host or '\\' in str(url) or '@' in parsed.netloc or re.search(r'[\x00-\x20\x7f]', str(url)):
        return False
    if GOOGLE_FORMS.match(url):
        return bool(google_form(url)) and google_form(url) in {google_form(broker.get(k)) for k in ('rights_url', 'website')} | {google_form(vouched)}
    return registered_domain(host) in their_domains(broker) or any(host == h or host.endswith('.' + h) for h in FORM_HOSTS)


def strangers_forms(text, broker):
    """Google Forms a reply links to that are not the broker's own, as far as anyone can tell: set aside, and named."""
    found = (url.rstrip('.,;:!?') for url in re.findall(r'https://[^\s"<>\'\])]+', html.unescape(str(text))))
    return sorted({url for url in found if GOOGLE_FORMS.match(url) and not form_host_allowed(url, broker)})


def with_links(text, links):
    """A mail's text with its links after it, each with its own words before it ("Privacy Request Form https://..."): the
    text may show a link shortened, or only its words. A link that is only a word or two ("this page", "here") gets the start
    of its sentence too, which says what it is for: "to see or delete your data, please visit this page"."""
    flat, at, out = ' '.join(str(text).split()), 0, [str(text)]
    for url, words in links or []:
        words = ' '.join(str(words).split())
        if words and len(words.split()) <= 5 and '//' not in words:
            place = re.compile(r'(?<!\w)' + re.escape(words) + r'(?!\w)', re.IGNORECASE).search(flat, at)
            if place:  # the links come in the order they stand in the text
                at = place.end()
                words = re.split(r'[.!?;]\s', flat[max(0, place.start() - 160):place.start()])[-1] + words
        out.append(words + ' ' + url)
    return NEXT_LINK.join(out)


def without_place(link):
    """A link without the place on the page it jumps to. "#/consumer/form" is no place: some sites keep their pages there."""
    bare, place = urllib.parse.urldefrag(link)
    return link if place.startswith(('/', '!')) else bare


def keep_form(state, request, text, links, profile):
    """Note the form a broker's reply names. On their own site or a privacy form service's it becomes the request's form.
    On any other site it is only shown to you, as anyone can make a form there. Returns the form kept, or ''."""
    broker, said = state['brokers'][request['broker']], with_links(text, links)
    link = form_link(said, broker, profile, request['ref'])
    request.pop('named_form', None)
    if request.get('form_by_you'):  # you gave the right one yourself
        return request['form_url']
    if link and link in request.get('form_tried', []):  # their automatic reply again: you are past that form
        return request['form_url']
    if link:
        request['form_url'] = link
    else:
        other = form_link(said, broker, profile, request['ref'], elsewhere=True)
        if other:
            request['named_form'] = other
    return link


def opt_out_form(text, broker, tried):
    """The link in a broker's mail to a form for opting out, on a site of theirs, or ''. `tried`: forms you have been to."""
    listed = {registered_domain(urllib.parse.urlsplit(addresses.web_address(site)).hostname or '') for site in re.split(r'[;,\s]+', str(broker.get('website') or '')) if '.' in site}
    same = lambda url: re.sub(r'^https://(?:www\.)?|/+$', '', without_place(url).lower())
    best, score = '', 0
    for found in re.finditer(r'https://[^\s"<>\'\])]+', html.unescape(str(text))):
        url = unwrapped(found.group(0).rstrip('.,;:!?'))
        parsed = urllib.parse.urlsplit(url)
        if parsed.query or '@' in url or same(url) in map(same, tried) or home_page(url, broker) or POLICY_PATH.search(parsed.path):  # with a query, it may be a link made for you alone
            continue
        if not (form_host_allowed(url, broker) or registered_domain(parsed.hostname or '') in listed):
            continue
        path = parsed.path.lower()
        points = 2 * bool(re.search(r'opt-?_?out|removal|suppress', path)) + bool(re.search(r'do-?_?not-?_?sell', path))
        # A privacy service's form has only numbers in its address: "Opt-Out Requests: click here https://..." says what it is.
        before = re.split(r'[.!?;]\s|https?://\S*', html.unescape(str(text))[max(0, found.start() - 160):found.start()])[-1]
        if not points and any((parsed.hostname or '').endswith('.' + h) for h in FORM_HOSTS) and re.search(r'\bopt(?:ing)?[- ]?out\b', before, re.I) and not re.search(r'\bagents?\b|unsubscribe|e-?mail|marketing|cookie|on behalf', before, re.I):
            points = 1
        if points > score and not re.search(r'account|unsubscribe|e-?mail|agent', path):
            best, score = url, points
    return best


# "form" in the address or the words of a link, but not in "information", "platform" or "format".
FORM_WORD = r'(?<!in)(?<!plat)(?<!per)form(?!at|al|er|ul)'


def unwrapped(url):
    """Where a link goes that Gmail wrapped in Google's redirect (google.com/url?q=...), or a broker's mail service in its
    own (Mailjet's x.mjt.lu/lnk/.../ and the address in base64), read from the link itself: nothing is opened."""
    try:
        parsed = urllib.parse.urlsplit(url)
        if (parsed.hostname or '').lower().endswith('.mjt.lu') and parsed.path.startswith('/lnk/'):
            last = parsed.path.rstrip('/').rsplit('/', 1)[1]
            inside = base64.urlsafe_b64decode(last + '=' * (-len(last) % 4)).decode('utf-8')
            return inside if re.fullmatch(r'https://[^\s"<>]+', inside) else url
        if (parsed.hostname or '').lower() not in ('www.google.com', 'google.com') or parsed.path != '/url':
            return url
        inside = urllib.parse.parse_qs(parsed.query)
    except ValueError:
        return url
    found = (inside.get('q') or inside.get('url') or [''])[0]
    return found if re.match(r'https://[^\s"<>]+$', found) else url


# Words before a link that say whom it is for: people who act for somebody else, or people in Europe.
FOR_AN_AGENT = r"\bagents?(?:[\'’]s?)? (?:portal|form|request)|\bfor (?:an |authori[sz]ed )?agents?\b|\bon behalf of\b"
FOR_EUROPE = r'\b(?:gdpr|eu|uk|eea|european union|united kingdom)\b'


# A page that closes an account with them. A data broker holds you without one, so it does nothing for you, or asks you to log in.
CLOSES_ACCOUNT = re.compile(r'(?:delet|clos|remov|eras|deactivat|cancel)[^/]*account(?!ab)|account(?!ab)[^/]*/?[^/]*(?:delet|clos|remov|eras|deactivat|cancel)', re.IGNORECASE)

# A page that only tells you what they hold: their page for deleting or opting out comes first.
TELLS_ONLY = re.compile(r'/(?:request|access|get|download|see|know)-?(?:my|your)-?(?:personal-?)?(?:info(?:rmation)?|data)/?$|right-?to-?know', re.IGNORECASE)


def form_link(text, broker, profile, ref='', elsewhere=False):
    """The form a reply sends you to, if it names one we may read, or, with `elsewhere`, one on a site that is not known
    to be theirs, where the words before it plainly hand you a form. A link carrying your email address or the request's
    reference was made for you alone, so it is never kept: following it would tell them you read their mail."""
    # "Our self-service tool at www.x.example/optout": an address written without its https://.
    text = re.sub(r'(?<![\w./@:=-])www\.(?=[\w-]+(?:\.[\w-]+)+/\w)', 'https://www.', html.unescape(str(text)), flags=re.IGNORECASE)
    mine = [v.strip().lower() for v in ','.join(filter(None, (profile.get('email'), profile.get('email2'), ref))).split(',') if v.strip()]
    best, score = '', 2 if elsewhere else -1
    tells, told = '', score
    for found in re.finditer(r'https://[^\s"<>\'\])]+', text):
        url = unwrapped(found.group(0).rstrip('.,;:!?'))
        if re.search(r'[…�]|\.\.\.', found.group(0) + text[found.end():found.end() + 3]):  # shortened for display: opens nowhere
            continue
        # Their home page is no form: it sends you looking, and the first form there may be for something else (issue: a quote form).
        if home_page(url, broker) or form_host_allowed(url, broker) == elsewhere or elsewhere and NO_FORM_THERE.search(url) or any(v in urllib.parse.unquote(url).lower() for v in mine) or re.search(r'satisfaction|survey|feedback|/rate', urllib.parse.urlsplit(url).path, re.I):  # a rate-our-service link is no form
            continue
        before = text[max(0, found.start() - 120):found.start()].lower().rsplit(NEXT_LINK, 1)[-1]
        path = urllib.parse.urlsplit(url).path.lower()
        if CLOSES_ACCOUNT.search(path) or re.search(r'/(?:purchase|checkout|cart|pricing)(?:/|$)', path):  # or a page that sells: one was an example of what a listing's address looks like
            continue
        points = (3 * bool(re.search(r'delet|eras', before)) + bool(re.search(FORM_WORD + r'|portal|request|privacy', before + url.lower())) - bool(re.search(r'opt.?out|unsubscribe', before))
                  # Words just before it that hand you a form ("submit a request through our portal at:"), and a path that is one.
                  + 3 * bool(re.search(r'portal|web ?form|request form|submit (?:a|your) (?:\w+ )?request|(?:fill|complete) (?:out |in )?(?:the|our|this)', before[-90:]))
                  + 2 * bool(re.search(FORM_WORD + r'|request|portal|dsar|rights|opt-?out|do-?not-?sell|delet|erasure', path))
                  - 6 * bool(re.search(FOR_AN_AGENT, before)) - 2 * bool(str(profile.get('country') or '').strip().lower() in laws.US_NAMES and re.search(FOR_EUROPE, before) and not re.search(r'\bccpa\b', before))
                  # Their privacy policy is where the registry already points: the reply cites it, it is not the form (issue: AppLovin).
                  - 4 * bool(re.search(r'polic(?:y|ies)\W{0,3}$', before) or POLICY_PATH.search(path)))
        if TELLS_ONLY.search(path):
            if points > told:
                tells, told = url, points
        elif points > score:
            best, score = url, points
    return best if best and score > 0 or not tells else tells


# The address of a privacy policy, not of a form: /privacy, /privacy-policy, /legal/privacy.html and the like.
POLICY_PATH = re.compile(r'(?:^|/)(?:privacy|privacy-?policy|privacy-?notice|policy|legal)(?:\.html?|\.aspx?|\.php)?/?$', re.IGNORECASE)
# The words of a link that hands you their request form, on a policy page.
FORM_WORDS = re.compile(r'\b(?:web ?form|request form|portal|submit (?:a |your )?(?:\w+ )?request|make a request|exercise (?:your|these) (?:\w+ )?rights|'
                        r'(?:privacy|data|rights|deletion|consumer) request|delete (?:my|your)|do not sell|opt[- ]?out (?:form|request)|click here to (?:submit|request|opt))', re.IGNORECASE)


def looks_like_policy(url):
    """A link to their privacy policy, where the form, if any, is a link inside it."""
    parsed = urllib.parse.urlsplit(str(url or ''))
    return bool(parsed.hostname) and not parsed.fragment and bool(POLICY_PATH.search(parsed.path))


def form_on_page(page, url, broker):
    """The link on one of their pages (their privacy policy) that most looks like their request form, or ''. Only https
    links on their own site or a privacy form service count; a link back to the same page, a survey, an email address or
    a download does not."""
    here = urllib.parse.urldefrag(url)[0].rstrip('/')
    best, score = '', 2  # it takes more than one weak sign
    for found in re.finditer(r'<a\b[^>]*?\bhref\s*=\s*["\']([^"\']+)["\'][^>]*>(.*?)</a\s*>', page, re.IGNORECASE | re.DOTALL):
        link = without_place(urllib.parse.urljoin(url, html.unescape(found.group(1).strip())))
        words = ' '.join(html.unescape(re.sub(r'<[^<>]+>', ' ', found.group(2))).split()).lower()
        before = ' '.join(html.unescape(re.sub(r'<[^<>]+>', ' ', page[max(0, found.start() - 400):found.start()])).split()).lower()[-160:]
        path = urllib.parse.urlsplit(link).path.lower()
        if (link.rstrip('/') == here or not form_host_allowed(link, broker) or re.search(r'satisfaction|survey|feedback|/rate', path)
                or re.search(r'\.(?:pdf|docx?|zip|png|jpe?g)$', path) or POLICY_PATH.search(path)):
            continue
        host = (urllib.parse.urlsplit(link).hostname or '').lower()
        points = (3 * bool(FORM_WORDS.search(words)) + 2 * bool(re.search(r'request|form|portal|dsar|rights|opt-?out|delet|erasure|do-?not-?sell', path))
                  + 2 * bool(re.search(r'delet|eras', words + ' ' + path)) + 2 * any(host == h or host.endswith('.' + h) for h in FORM_HOSTS)
                  + bool(FORM_WORDS.search(before)) - 2 * bool(re.search(r'cookie|unsubscribe|newsletter|careers?|press', words + ' ' + path))
                  - 3 * bool(NOT_YOURS.search(words + ' ' + path)))
        if points > score:
            best, score = link, points
    return best


# A form meant for someone other than you, a member of the public: their web-tracking data (found by a cookie or a
# device ID you would have to hand over), job applicants, staff.
NOT_YOURS = re.compile(r'\b(?:tagging|tracking (?:data|tags?)|cookies?|device (?:id|identifiers?)|advertising ids?|job applicants?|applicants?|'
                       r'candidates?|employees?|careers?|recruit\w*|staff)\b', re.IGNORECASE)
FOR_YOU = re.compile(r'\b(?:panel\w*|surveys?|consumers?|other data|general|individuals?|all other|everyone else|marketing)\b', re.IGNORECASE)
# How a page says it offers several forms, one for each kind of person.
CHOOSE = re.compile(r'\b(?:appropriate|relevant|applicable) form|\bform\(s\)|\bforms (?:linked )?below|depending on your relationship|'
                    r'\b(?:select|choose) the (?:form|option|request type) that', re.IGNORECASE)
HEADING = re.compile(r'<(h[1-6]|strong|b)\b[^>]*>(.*?)</\1\s*>', re.IGNORECASE | re.DOTALL)
FORMISH_PATH = re.compile(r'request|rights|dsr|dsar|form|opt-?out|delet', re.IGNORECASE)
READING_PATH = re.compile(r'notice|polic|statement|terms|faq|blog|news|press|cookie-?settings|contact|quote|demo|sales|support|subscribe|log-?in|sign-?in', re.IGNORECASE)  # not a request form


def text_of(fragment):
    return ' '.join(html.unescape(re.sub(r'<[^<>]+>', ' ', fragment)).split())


def form_among_forms(page, url, broker):
    """On a page that offers several request forms, one for each relationship with them ("fill out the appropriate
    form(s) linked below"): the one for you, a member of the public. Each link is judged by its own words, the words
    just after it and the heading it sits under. A form for their tracking data, job applicants or staff is never it.
    '' when the page offers no such choice, or no one form is clearly yours."""
    if not CHOOSE.search(text_of(page)):
        return ''
    here = urllib.parse.urldefrag(url)[0].rstrip('/')
    last = urllib.parse.urlsplit(here).path.rstrip('/').rsplit('/', 1)[-1].lower()
    headings = [(m.start(), text_of(m.group(2))) for m in HEADING.finditer(page)]
    scores, theirs = {}, set()
    for found in re.finditer(r'<a\b[^>]*?\bhref\s*=\s*["\']([^"\']+)["\'][^>]*>(.*?)</a\s*>', page, re.IGNORECASE | re.DOTALL):
        link = without_place(urllib.parse.urljoin(url, html.unescape(found.group(1).strip())))
        path = urllib.parse.urlsplit(link).path.rstrip('/').lower()
        if (link.rstrip('/') == here or path.rsplit('/', 1)[-1] == last  # the same page, or the same page in another language
                or not form_host_allowed(link, broker) or not FORMISH_PATH.search(path) or READING_PATH.search(path) or POLICY_PATH.search(path)):
            continue
        heading = ([text for at, text in headings if at < found.start()] or [''])[-1]
        about = ' '.join((text_of(found.group(2)), text_of(re.split(r'(?i)</?(?:p|h[1-6]|li|div|br|tr|td)\b', page[found.end():found.end() + 300], maxsplit=1)[0])[:60], heading, path))
        if NOT_YOURS.search(about):  # said anywhere on the page to be for someone else: never yours
            theirs.add(link)
        scores[link] = max(scores.get(link, 0), 1 + 2 * bool(FOR_YOU.search(about)))
    scores = {link: -5 if link in theirs else points for link, points in scores.items()}
    ranked = sorted(scores.items(), key=lambda item: -item[1])
    if len(ranked) < 2 or ranked[0][1] <= 0 or len(ranked) > 1 and ranked[1][1] == ranked[0][1]:
        return ''
    return ranked[0][0]


def form_here(page):
    """Whether a page has a request form on it, not only a link to one: it asks for an email address and offers to
    delete your information or to stop its sale. A quote, contact or newsletter form does not."""
    page = re.sub(r'(?is)<!--.*?-->|<(script|style)\b.*?</\1\s*>', ' ', page)
    for form in re.findall(r'(?is)<form\b.*?</form\s*>', page):
        said = text_of(form) + ' ' + ' '.join(html.unescape(v) for v in re.findall(r'(?i)\bvalue\s*=\s*"([^"]*)"', form))
        if re.search(r'(?i)<input\b[^>]*\b(?:type|name|id)\s*=\s*["\'][^"\']*e-?mail', form) and ASKS_HERE.search(said):
            return True
    return False


ASKS_HERE = re.compile(r'\b(?:delet\w+|eras\w+|remov\w+) (?:of )?(?:all )?(?:my|your) (?:personal )?(?:information|info|data)\b|\bdo not sell\b|'
                       r'\bopt(?:ing)?[- ]out of (?:the )?(?:shar\w+|sale|selling)\b', re.IGNORECASE)


def on_their_own_site(url, broker):
    """A page on the broker's own site, not a privacy form service's: one that may be a page of forms."""
    host = (urllib.parse.urlsplit(str(url or '')).hostname or '').lower()
    return (str(url or '').lower().startswith('https://') and registered_domain(host) in their_domains(broker)
            and not any(host == h or host.endswith('.' + h) for h in FORM_HOSTS))


POLICY_LOOKS = 10  # policy pages read in one go, at most: each is one page fetched from their site


def policy_on_page(page, url, broker):
    """The link to their privacy policy on one of their pages (their home page), on their own site, or ''. A page of its
    own for it comes before one it shares, such as terms-privacy-disclaimer."""
    first = ''
    for found in re.finditer(r'<a\b[^>]*?\bhref\s*=\s*["\']([^"\']+)["\'][^>]*>(.*?)</a\s*>', page, re.IGNORECASE | re.DOTALL):
        link = urllib.parse.urldefrag(urllib.parse.urljoin(url, html.unescape(found.group(1).strip())))[0]
        words = ' '.join(html.unescape(re.sub(r'<[^<>]+>', ' ', found.group(2))).split()).lower()
        host = (urllib.parse.urlsplit(link).hostname or '').lower()
        if link.lower().startswith('https://') and registered_domain(host) in their_domains(broker) and (
                looks_like_policy(link) or re.search(r'\bprivacy (?:policy|notice)\b', words)):
            if re.search(r'/privacy(?:[-_]?(?:policy|notice|statement))?(?:\.\w+)?/?$', urllib.parse.urlsplit(link).path, re.IGNORECASE):
                return link
            first = first or link
    return first


def find_forms_in_policies(state, read=None, most=POLICY_LOOKS):
    """For forms waiting on you whose link is only their privacy policy, or only their home page (a broker whose email
    bounced and whose record names no privacy page): read that page once, on their own site, and keep the request form
    it links to. A home page that is the request form itself is kept as it is. From any other home page it is the form
    inside the privacy policy it links to, or else that policy: the first form on a home page is most often for
    something else, such as a quote. Nothing about you is sent, and a page that
    cannot be read changes nothing.

    A page on their own site that offers several forms, one for each kind of person (Comscore's: web-tracking data,
    panel and other data, job applicants), is followed to the one for you, whether it was their form link or the link
    their policy gave."""
    found, watch = [], timings.Stopwatch('privacy pages read for form links')
    asks = lambda r: records.form_waiting(r) or r['state'] == 'bounced' and r.get('bounced_to') or r['state'] == 'unreachable'  # a dead address: is there a form instead?
    page_of = lambda address: watch.timed('page from their site', read or read_page, address, broker)
    for request in [r for r in state['requests'].values() if asks(r) and not r.get('policy_read') and not r.get('form_by_you') and not last_page(r) and r['broker'] not in state.get('skip', [])
                    and (looks_like_policy(request_form(state, r)) or on_their_own_site(request_form(state, r), state['brokers'][r['broker']]))][:most]:
        broker, url = state['brokers'][request['broker']], request_form(state, request)
        given = url
        request['policy_read'] = clock.day(clock.now())
        policy, chosen, link = '', '', ''
        unreadable = (errors.Oops, urllib.error.URLError, OSError, ValueError, http.client.HTTPException)
        try:
            if home_page(url, broker):
                page = page_of(url)
                if form_here(page):
                    request.update(form_url=url, home_form=url)
                    if request['state'] in ('bounced', 'unreachable'):
                        request.pop('unreachable', None)
                        request.pop('form_walls', None)
                        after_bounce(state, request)
                    records.log(request, 'Their home page is their request form: ' + url + '.')
                    found.append({'ref': request['ref'], 'broker': broker['name'], 'form': url})
                    continue
                policy = policy_on_page(page, url, broker)
                if not policy:
                    continue
                url = policy
            if policy or looks_like_policy(url):
                link = form_on_page(page_of(url), url, broker)
            else:  # their form link: a page of several forms, or the form itself
                chosen = link = form_among_forms(page_of(url), url, broker)
        except unreadable:
            pass
        if link and not chosen and on_their_own_site(link, broker):  # the link their policy gave may be a page of forms itself
            try:
                chosen = form_among_forms(page_of(link), link, broker)
            except unreadable:
                pass
        if request['state'] == 'unreachable' and (not link or link == given):  # nothing new for one that cannot be reached
            continue
        if chosen and chosen != link:
            records.log(request, 'Their privacy policy links ' + link + ', a page of several forms.')
            link = chosen
        if link:
            request['form_url'] = link
            if request['state'] in ('bounced', 'unreachable'):
                request.pop('unreachable', None)
                request.pop('form_walls', None)  # what you said was about the page they gave before
                after_bounce(state, request)
            records.log(request, ('Their form link was a page of several forms; the one for you is ' + link + '.') if chosen else (
                'Their form link was their ' + ('home page' if policy else 'privacy policy') + '; the request form '
                + ('their privacy policy ' if policy else 'it ') + 'links to is ' + link + '.'))
            found.append({'ref': request['ref'], 'broker': broker['name'], 'form': link})
        elif policy:
            request['form_url'] = policy
            records.log(request, 'Their form link was their home page; their privacy policy is ' + policy + ', and it links no form.')
            if request['state'] != 'bounced':
                found.append({'ref': request['ref'], 'broker': broker['name'], 'form': policy})
    for request in state['requests'].values():  # put among the forms by an older version, with no form to fill in
        dead = str(request.get('bounced_to') or '').lower()
        if (dead and request['state'] == 'form' and request.get('policy_read') and not known_form(state, request) and request['broker'] not in state.get('skip', [])
                and dead == str(state['brokers'][request['broker']].get('email') or '').lower() and not any('Reply: use_form' in line for line in request['log'])):
            after_bounce(state, request)
            records.log(request, 'No form found on their website, so this is down as a dead address.')
        elif (request['state'] == 'form' and (request.get('replies') or [{}])[-1].get('kind') == 'bounced' and unusable_form(request)
                and request['broker'] not in state.get('skip', []) and records.dead_address(state, request)):  # put back by an older version
            note_bounce(state, request)
            after_bounce(state, request)
            records.log(request, 'You said their form cannot be used, so this is down as a dead address.')
    if watch.steps and read is None:  # pages really fetched: those take time too
        watch.write()
    return found


class StayOnTheirSite(urllib.request.HTTPRedirectHandler):
    """Every hop of a redirect is checked before it is asked for, not only the page it ends on."""

    def __init__(self, broker):
        self.broker = broker

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        sent_by_them = registered_domain(urllib.parse.urlsplit(req.full_url).hostname or '') in their_domains(self.broker)  # their own site vouches for a Google Form
        if not form_host_allowed(newurl, self.broker, newurl if sent_by_them else ''):  # refused before it is asked for: no request ever reaches it
            where = urllib.parse.urlsplit(newurl)
            raise errors.Oops('Their page sent me on to ' + where.scheme + '://' + (where.hostname or '') + ', which is not ' + self.broker['name'] + '\'s own https site or a privacy form service, so I stopped.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


UNSENDABLE = ('I could not send that form\'s address as it is written, so the page was not read. That is a limit of this check, not a sign '
              'that their form is broken: open the address in your browser.')


def as_sent(url):
    """The address in the plain characters a web request is made of. A long dash or an accented letter after the site's
    name goes out in its percent form, the way a browser sends it. A site's name with such a letter is not sent: turned
    into plain letters here, it could name another site than the one a browser opens."""
    site, rest = re.match(r'([^/?#]*//[^/?#]*)(.*)', url, re.DOTALL).groups()
    if not site.isascii():
        raise errors.Oops(UNSENDABLE)
    return site + re.sub(r'[^\x00-\x7f]+', lambda found: urllib.parse.quote(found.group(0)), rest)


def read_page(url, broker, vouched=''):
    """Fetch one form page, the way a browser asks for it, but with no cookies and nothing about you. A redirect is
    followed only while every hop stays on the broker's domain or the form services."""
    if not form_host_allowed(url, broker, vouched):
        raise errors.Oops('That page is not on ' + broker['name'] + '\'s own website or a privacy form service, so it is not read.')
    asked = urllib.request.Request(as_sent(url), headers={'User-Agent': 'anti_data_broker/' + VERSION + ' (reads what a privacy form asks for)', 'Accept': 'text/html,*/*'})
    # Only from public addresses: a broker's name, or a broker added by hand, could point at this computer or your own network.
    from . import publicnet
    with urllib.request.build_opener(StayOnTheirSite(broker), publicnet.PublicHTTPS).open(asked, timeout=30) as response:  # nosec B310
        return response.read(8 * 1024 * 1024).decode('utf-8', 'replace')


def onetrust_fields(page):
    """OneTrust forms carry their whole setup in the page: every question, whether it is required, the rules that show
    it, and the checks after you submit."""
    found = re.search(r'<script id="dsar-components-state" type="application/json">(.*?)</script>', page, re.DOTALL)
    if not found:
        return None
    raw = found.group(1)
    for coded, plain in (('&q;', '"'), ('&s;', "'"), ('&l;', '<'), ('&g;', '>'), ('&a;', '&')):
        raw = raw.replace(coded, plain)
    body = next((v.get('body') for k, v in json.loads(raw).items() if '/webform/' in k and isinstance(v, dict)), None)
    if not isinstance(body, dict):
        return None
    words = next((body.get('formTranslations', {}).get(code) for code in ('en-us', 'en') if body.get('formTranslations', {}).get(code)), {})
    deletion = {t['fieldName'] for t in body.get('requestTypes', []) if t.get('isSelected') and re.search(r'delet|eras', str(words.get(t['fieldName'], '')), re.IGNORECASE)}
    fields = []
    for field in body.get('formFields', []):
        if not field.get('isSelected') or field.get('isHidden') or field.get('inputType') == 'TextBlock':
            continue
        required = 'yes' if field.get('isRequired') else 'no'
        if required == 'yes' and field.get('hasVisibilityRule'):
            rules = (field.get('visibilityRules') or {}).get('rules') or []
            conditions = [c for rule in rules for c in rule.get('ruleConditions', [])]
            if rules and all(c.get('selectedField') == 'requestTypes' for c in conditions) and all(a.get('action') == 'SHOW_QUESTION' for rule in rules for a in rule.get('actions', [])):
                if not any(s.get('valueToCompareWith') in deletion for c in conditions for s in c.get('ruleSubConditions', [])):
                    continue  # shown only for other kinds of request, never for a deletion
            else:
                required = 'sometimes'
        fields.append({'label': addresses.printable(words.get(field.get('fieldKey')) or field.get('fieldKey'))[:120], 'type': field.get('inputType', ''), 'required': required})
    checks = body.get('idVerification') or {}
    if any(s.get('fieldName') == 'AttachmentSubmission' and s.get('value') for s in body.get('formSettingInputs', [])):
        fields.append({'label': 'Attach a file', 'type': 'File', 'required': 'no'})
    return {'made_with': 'OneTrust', 'fields': fields, 'email_check': bool(checks.get('EmailVerification')), 'phone_check': bool(checks.get('EnablePhoneNumberVerification')),
            'id_check': bool(checks.get('IdVerificationEnabled')) and 'NoVerificationApplied' not in (checks.get('DefaultIdVerification') or [])}


def google_form_fields(page):
    """A Google Form lists its questions in the page. Questions after the first section may be skipped, depending on
    the answers, so there they count as asked only sometimes."""
    found = re.search(r'FB_PUBLIC_LOAD_DATA_\s*=\s*(\[.*?\]);\s*</script>', page, re.DOTALL)
    if not found:
        return None
    fields, section = [], 0
    for item in json.loads(found.group(1))[1][1] or []:
        if item[3] == 8:
            section += 1
        if item[3] in (6, 8, 11, 12) or len(item) < 5 or not item[4]:
            continue
        required = bool(item[4][0][2]) if len(item[4][0]) > 2 else False
        fields.append({'label': ' '.join(addresses.printable(item[1] or '').split())[:120], 'type': 'File' if item[3] == 13 else 'Select' if item[3] in (2, 3, 4, 5, 7) else 'Text',
                       'required': ('sometimes' if section else 'yes') if required else 'no'})
    return {'made_with': 'Google Forms', 'fields': fields, 'email_check': False, 'phone_check': False, 'id_check': False}


class FormReader(html.parser.HTMLParser):
    """The questions of a plain web form: each input, box and list, its label, and whether it must be filled."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.labels, self.controls, self.label, self.waiting, self.form, self.musts, self.searches = {}, [], None, '', 0, {}, set()

    def handle_starttag(self, tag, attrs):
        a = {k: v or '' for k, v in attrs}
        kind = a.get('type', '').lower()
        if tag == 'form':
            self.form, self.waiting = self.form + 1, ''
            if re.search(r'(?<![a-z])search', ' '.join(a.get(k, '') for k in ('action', 'role', 'id', 'class')), re.IGNORECASE):  # not "research"
                self.searches.add(self.form)
        elif tag == 'label':
            self.label = {'for': a.get('for', ''), 'text': [], 'controls': []}
        elif tag == 'span' and 'required' in a.get('class', '') and self.label is not None:
            self.label['text'].append('*')
        elif tag == 'input' and kind == 'hidden' and a.get('name', '').lower() == 'required':
            # Mail-a-form scripts list the fields that must be filled in a hidden box.
            self.musts.setdefault(self.form, set()).update(n.strip().lower() for n in a.get('value', '').split(',') if n.strip())
        elif tag in ('input', 'select', 'textarea') and kind not in ('hidden', 'submit', 'button', 'reset', 'image', 'search'):
            control = {**a, 'tag': tag, 'form': self.form, 'label': ''}
            if self.label is not None:
                self.label['controls'].append(control)
            elif kind not in ('radio', 'checkbox'):
                control['label'] = self.waiting  # <label>Name</label><input>: the label just before it, if any
            self.waiting = ''
            self.controls.append(control)

    def handle_data(self, data):
        if self.label is not None:
            self.label['text'].append(data)

    def handle_endtag(self, tag):
        if tag == 'label' and self.label is not None:
            text = ' '.join(''.join(self.label['text']).split())
            if self.label['for']:
                self.labels[self.label['for']] = text
            elif self.label['controls']:
                for control in self.label['controls']:
                    control['label'] = text
            else:
                self.waiting = text
            self.label = None


def field_name(name):
    """A field's name as the site knows it; some hide it in base64 to put off robots."""
    try:
        plain = base64.b64decode(name, validate=True).decode('ascii')
    except (ValueError, UnicodeDecodeError):
        return name
    return plain if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', plain) else name


def html_form_fields(page):
    reader = FormReader()
    reader.feed(page)
    forms = {}
    for control in reader.controls:
        if control.get('type', '').lower() in ('radio', 'checkbox') or control['form'] in reader.searches:
            continue
        label = reader.labels.get(control.get('id', '')) or control['label'] or control.get('aria-label') or control.get('placeholder') or ''
        forms.setdefault(control['form'], []).append((label, control))
    for number, controls in list(forms.items()):
        labels = [label for label, _ in controls if label]
        if labels and all(re.search(r'\bsearch\b|what can we help you find', label, re.IGNORECASE) for label in labels):
            del forms[number]  # the site's search box is not a privacy form
    if not forms:
        return None
    # The privacy form is the one with the most labelled questions, not the site's search box.
    number, controls = max(forms.items(), key=lambda item: (sum(1 for label, _ in item[1] if label), len(item[1])))
    labelled = any(label for label, _ in controls)
    musts, fields, seen = reader.musts.get(number, set()), [], set()
    for label, control in controls:
        # Some forms mark a must only with the class "required" (class="textbox required").
        marked = 'required' in control or control.get('aria-required') == 'true' or 'required' in (control.get('class') or '').lower().split() or field_name(control.get('name', '')).lower() in musts
        if labelled and not label and not marked:
            continue  # a box nobody can see the question for, and nobody must fill, is a trap for robots
        label = label or control.get('name', '')
        name = control.get('name') or label
        if not label or name in seen:
            continue
        seen.add(name)
        required = marked or '*' in label or '(required)' in label.lower()
        fields.append({'label': addresses.printable(re.sub(r'\(required\)', '', label, flags=re.IGNORECASE).replace('*', '')).strip()[:120], 'type': 'File' if control.get('type', '').lower() == 'file' else 'Text', 'required': 'yes' if required else 'no'})
    return {'made_with': 'a plain web form', 'fields': fields, 'email_check': False, 'phone_check': False, 'id_check': False} if fields else None


def check_form(url, broker, read=None):
    """Read their form and say what it would take from you, compared with what your letter already gave them.
    Nothing is filled in or sent; the page is only read."""
    page = (read or read_page)(url, broker)
    try:
        form = onetrust_fields(page) or google_form_fields(page) or html_form_fields(page)
    except (LookupError, TypeError, AttributeError, ValueError, RecursionError):  # a page shaped unlike any we know is unknown, not a crash
        form = None
    if not form:
        return {'url': url, 'made_with': 'unknown', 'fields': [], 'needs': [], 'may_need': [], 'optional': [], 'checked': clock.day(clock.now()),
                'meaning': 'Their form is built by scripts as it opens, so its questions cannot be read from here. Open it and look before you type anything.'}
    for field in form['fields']:
        field['asks'] = asks_for(field['label'], field['type'])
        if field['required'] == 'yes' and re.search(r'\bagent\b|authori[sz]|on (?:someone|somebody)(?: else)?.s behalf|behalf of', field['label'], re.IGNORECASE):
            field['required'] = 'sometimes'  # asked of someone acting for you, not of you
    beyond = lambda level: sorted({f['asks'] for f in form['fields'] if f['required'] == level and f['asks'] and f['asks'] not in LETTER_GIVES})
    needs, may_need = beyond('yes'), [a for a in beyond('sometimes') if a not in beyond('yes')]
    optional = [a for a in beyond('no') if a not in needs + may_need]
    if form['id_check']:
        needs = sorted(set(needs) | {'identity document'})
    words = ['Made with ' + form['made_with'] + '.']
    if needs:
        words.append('It insists on: ' + ', '.join(needs) + '. Your letter did not give them ' + ('that' if len(needs) == 1 else 'those') + '. ' +
                     ('A document or a photo of you is a wall: run "noid" for this request instead. ' if 'identity document' in needs or 'photo of you' in needs else '') +
                     'You can leave it: your request by email stands.')
    else:
        words.append('It needs nothing your letter did not already give them.')
    if may_need:
        words.append('Depending on your answers it may also ask for: ' + ', '.join(may_need) + '.')
    if optional:
        words.append('Leave these empty, they are optional: ' + ', '.join(optional) + '.')
    words += ['It sends a link to your email to confirm.'] * form['email_check'] + ['It wants to confirm your phone number.'] * form['phone_check']
    return {'url': url, 'made_with': form['made_with'], 'fields': form['fields'], 'needs': needs, 'may_need': may_need, 'optional': optional,
            'email_check': form['email_check'], 'phone_check': form['phone_check'], 'checked': clock.day(clock.now()), 'meaning': ' '.join(words)}


def last_page(request):
    """The page that finishes your request, from the link they mailed you after their first form, while it waits for you in Forms.
    Made for you alone and often good for a day: only you open it, and nothing here looks at it first."""
    return request['last_page'][0] if request.get('last_page') and request['state'] == 'form' else ''


def request_form(state, request):
    """The form for this request: the last page they mailed you, the one their reply named, or their privacy page."""
    return last_page(request) or request.get('form_url') or addresses.form_url(state['brokers'][request['broker']])


def known_form(state, request):
    """Their form, when one is known: '' when all there is on record is their privacy policy or their home page, unless
    that home page was read and has the form on it."""
    url = request_form(state, request)
    return url if request.get('form_by_you') or last_page(request) or url and request.get('home_form') == url else '' if not url or looks_like_policy(url) or home_page(url, state['brokers'][request['broker']]) else url


FORM_WALLS = ('not_resident', 'form_broken', 'site_blocked')


def unusable_form(request):
    """Why you said their form cannot be used, if you did."""
    return list(dict.fromkeys([*request.get('form_walls', []), *(kind for kind in FORM_WALLS if kind in request['answers']),
                               *(['wants_id'] if templates.ID_WALL in request.get('body', '') else [])]))


def note_bounce(state, request):
    """A letter to request['bounced_to'] came back: that address is remembered as dead, and what the letter said about
    their form was never heard, so the next one says it again."""
    request['dead_addresses'] = {**records.dead_addresses(state, request), str(request['bounced_to']).lower(): clock.day(clock.now())}
    walls = unusable_form(request)
    if walls:
        request['form_walls'] = walls
        request['answers'] = [kind for kind in request['answers'] if kind not in FORM_WALLS]


def after_bounce(state, request):
    """The address is dead: their form if one is known and you did not say it cannot be used, otherwise a dead address.
    The next inbox check looks on their website for a form and for another address."""
    if known_form(state, request) and not unusable_form(request):
        request.update(state='form', via='form', body=templates.form_text(person.need_profile(state), request['law'], request['ref']))
    else:
        request['state'] = 'bounced'
        for old in ('via', 'verify_link', 'verify_more', 'verify_about', 'verify_code', 'verify_opt_out', 'verify_access', 'verify_reply', 'before_verify'):
            request.pop(old, None)


def form_check(state, ref, url=''):
    """Read the form for a request (or another page of the same broker's that you give) and keep what it asks for with the request."""
    request = state['requests'].get(str(ref or '').strip())
    if not request:
        raise errors.Oops('No request with reference ' + str(ref) + '.')
    broker = state['brokers'][request['broker']]
    given = str(url or '').strip()  # a Google Form the person gives is read for them; reading it does not make it the broker's
    if not given and last_page(request):
        raise errors.Oops('This is the last page of their form, from a link made for you alone, so it is not looked at ahead of you. Open it yourself.')
    url = given or request_form(state, request)
    if not url:
        raise errors.Oops(broker['name'] + ' has no form page on record. Give its address.')
    if not given and not request.get('form_by_you') and looks_like_policy(url):  # their privacy policy, not a form: the form is a link inside it
        try:
            inside = form_on_page(read_page(url, broker), url, broker)
        except (errors.Oops, urllib.error.URLError, OSError, ValueError, http.client.HTTPException):
            inside = ''
        request['policy_read'] = clock.day(clock.now())
        if inside:
            request['form_url'] = url = inside
            records.log(request, 'Their form link was their privacy policy; the request form it links to is ' + inside + '.')
    try:
        found = check_form(url, broker, read=lambda page, whose: read_page(page, whose, given))
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as problem:
        raise errors.Oops('Their form could not be read: ' + (str(getattr(problem, 'reason', '') or problem) or type(problem).__name__)[:160]) from None
    if GOOGLE_FORMS.match(url) and not form_host_allowed(url, broker):
        found['meaning'] = ('This Google Form is not the one in ' + broker['name'] + '\'s record, and anyone can make one: fill it in only if you know it is theirs. ') + found['meaning']
    request['form_check'] = {k: found[k] for k in ('url', 'made_with', 'needs', 'may_need', 'optional', 'checked', 'meaning')}
    records.log(request, 'Form read: ' + (', '.join(found['needs']) or 'nothing') + ' beyond what the letter gave.')
    return {'ref': request['ref'], 'broker': broker['name'], **found}
