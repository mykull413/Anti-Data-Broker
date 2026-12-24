"""You: the details a letter carries, and free official steps for where you live."""

import datetime
import re

from . import clock, errors, laws


def set_profile(state, name, email, city, region, country, place, email2='', reply_only=False, alias_domain='', street=None, postcode=None, phone=None, birthday=None, ad_id=None):
    """reply_only: `email` is a mailbox made only for these requests, so no broker can hold it. Letters then give
    brokers only the addresses in `email2` to find you by, and ask them not to add the new address to your records.
    alias_domain: your own catch-all domain; each broker is then written from an address of its own there.
    street, postcode, phone, birthday, ad_id: optional; None keeps what was saved. Which details go into letters and which into forms
    is your choice (set_use), kept across setups."""
    old = state.get('profile') or {}
    extra = {key: ' '.join(str(old.get(key, '') if value is None else value).split()) for key, value in (('street', street), ('postcode', postcode), ('phone', phone), ('birthday', birthday), ('ad_id', ad_id))}
    extra['birthday'] = read_birthday(extra['birthday']) if extra['birthday'] else ''
    extra['ad_id'] = read_ad_id(extra['ad_id']) if extra['ad_id'] else ''
    name = ' '.join(name.split()) if isinstance(name, str) else ''
    email, reply_only, alias_domain = str(email).strip(), reply_only is True, str(alias_domain or '').strip().lower().lstrip('@')
    others = [address.strip() for address in str(email2 or '').split(',') if address.strip()]  # brokers may hold several
    others = [address for n, address in enumerate(others) if address.lower() not in [a.lower() for a in others[:n]]]  # the same one typed twice counts once
    email2 = ', '.join(others)
    checks = [(any(c.isalpha() for c in name), 'Enter your full legal name as you use it.'), (all(re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', address) for address in [email] + others), 'That does not look like an email address.'),
              (email.lower() not in (address.lower() for address in others), 'The other email has to be different from the first one.'), (place in laws.PLACES, 'Where you live must be one of: ' + ', '.join(laws.PLACES)),
              (email2 or not reply_only, 'An address used only for privacy requests needs the address brokers know as the other email, so they can find you.'),
              (not alias_domain or re.fullmatch(r'([a-z0-9-]+\.)+[a-z]{2,}', alias_domain), 'That does not look like a domain, such as optout.example.com.'),
              (not extra['phone'] or re.fullmatch(PHONE, extra['phone']), 'That does not look like a phone number. Use digits, spaces, +, - and brackets.'),
              (not extra['postcode'] or re.fullmatch(POSTCODE, extra['postcode']), 'That does not look like a ZIP or postal code.')]
    if not all(fine for fine, _ in checks):
        raise errors.Oops(next(why for fine, why in checks if not fine))
    state['profile'] = {'name': name, 'email': email, **({'email2': email2} if email2 else {}), **({'alias_domain': alias_domain} if alias_domain else {}), 'city': ' '.join(str(city).split()), 'region': ' '.join(str(region).split()), 'country': ' '.join(str(country).split()), 'place': place, **({'reply_only': True} if reply_only else {}),
                        **{key: value for key, value in extra.items() if value}, **({'uses': old['uses']} if old.get('uses') else {}),
                        **({'servers': old['servers']} if old.get('servers') else {})}
    return state['profile']


PHONE = r'\+?[0-9(][0-9 ().-]{5,22}[0-9](?: ?(?:x|ext\.?) ?[0-9]{1,6})?'
POSTCODE = r'[A-Za-z0-9][A-Za-z0-9 -]{1,10}'

# The details you can choose where to use. Your name and the address that sends the letters are always given: a
# broker cannot find you or answer you without them.
DETAILS = [('email2', 'Other email addresses'), ('street', 'Street address'), ('city', 'City'), ('region', 'State or region'),
           ('postcode', 'ZIP or postal code'), ('country', 'Country'), ('phone', 'Phone number'), ('birthday', 'Date of birth'),
           ('ad_id', 'Advertising ID')]
IN_LETTERS = {'email2', 'city', 'region', 'country'}  # the rest is left out of letters unless you choose: a broker may not hold it yet
# Never in a letter by itself: 'letters' lets you send it to a broker that asks for it (tracker.send_it).
ONLY_WHEN_ASKED = {'street': 'street address', 'phone': 'phone number', 'ad_id': 'advertising ID'}
ONLY_IF_YOU_SAY = {'ad_id'}  # out of letters and forms alike until you tick it: it ties your phone to your name
PLACES_USED = ('letters', 'forms')


def uses(profile, key, where):
    """Whether one of your details goes into letters, or is filled into forms. Letters by default carry only what finds
    you (emails and the place you live); forms get everything you saved but your advertising ID. For the
    ones in ONLY_WHEN_ASKED, 'letters' only means you may send it to a broker that asks."""
    if key == 'email2' and where == 'letters' and profile.get('reply_only'):
        return True  # a mailbox made only for these requests: brokers find you by the other addresses alone
    chosen = (profile.get('uses') or {}).get(key) or {}
    return chosen[where] if where in chosen else (key in IN_LETTERS if where == 'letters' else key not in ONLY_IF_YOU_SAY)


def used_in(profile, where):
    """Your details with the ones you keep out of `where` (letters or forms) taken away."""
    return {k: v for k, v in profile.items() if k not in dict(DETAILS) or uses(profile, k, where)}


def set_use(state, key, where, on):
    profile = need_profile(state)
    if key not in dict(DETAILS) or where not in PLACES_USED:
        raise errors.Oops('Choose one of ' + ', '.join(dict(DETAILS)) + ', and letters or forms.')
    if key == 'email2' and where == 'letters' and profile.get('reply_only') and not on:
        raise errors.Oops('Your sending address is used only for these requests, so letters must give your other addresses for brokers to find you by.')
    profile.setdefault('uses', {}).setdefault(key, {})[where] = bool(on)
    if key in ONLY_WHEN_ASKED and where == 'letters':
        return ('When a broker asks for your ' + ONLY_WHEN_ASKED[key] + ' by email, the Message Tool now has a button to send it. Nothing sends it by itself.' if on else
                'Your ' + ONLY_WHEN_ASKED[key] + ' is kept out of your emails.')
    return dict(DETAILS)[key] + (' goes into ' if on else ' is kept out of ') + ('your letters' if where == 'letters' else 'the forms the browser button fills in') + '.'


def read_ad_id(text):
    """A phone's advertising ID, like 38400000-8cf0-11bd-b23e-10b96e40000d, typed with or without its dashes."""
    plain = re.sub(r'[\s{}-]', '', str(text)).lower()
    if not re.fullmatch(r'[0-9a-f]{32}', plain):
        raise errors.Oops('That does not look like an advertising ID. It has 32 letters (a to f) and numbers, like 38400000-8cf0-11bd-b23e-10b96e40000d.')
    if not plain.strip('0'):
        raise errors.Oops('An advertising ID of only zeros means your phone has none: ad tracking is off, or the ID was deleted. Leave this box empty.')
    return '-'.join((plain[:8], plain[8:12], plain[12:16], plain[16:20], plain[20:]))


MONTHS = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december']


def read_birthday(text):
    """A date of birth as you type it: 1980-04-23, 04/23/1980 (month first), April 23 1980 or 23 April 1980. Kept
    as 1980-04-23, so it is never read the wrong way round."""
    text = ' '.join(str(text).replace(',', ' ').split()).lower()
    month = lambda word: next((n + 1 for n, m in enumerate(MONTHS) if len(word) >= 3 and m.startswith(word.rstrip('.'))), 0)
    found = re.fullmatch(r'(\d{4})-(\d{1,2})-(\d{1,2})', text)
    parts = (found.group(1), found.group(2), found.group(3)) if found else None
    found = None if parts else re.fullmatch(r'(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})', text)
    parts = parts or ((found.group(3), found.group(1), found.group(2)) if found else None)
    found = None if parts else re.fullmatch(r'([a-z.]+) (\d{1,2}) (\d{4})|(\d{1,2}) ([a-z.]+) (\d{4})', text)
    if not parts and found:
        word, day, year = (found.group(1), found.group(2), found.group(3)) if found.group(1) else (found.group(5), found.group(4), found.group(6))
        parts = (year, month(word), day) if month(word) else None
    try:
        born = datetime.date(int(parts[0]), int(parts[1]), int(parts[2])) if parts else None
    except ValueError:
        born = None
    if not born or born.year < 1900 or born.isoformat() > clock.day(clock.now()):
        raise errors.Oops('That does not look like a date of birth. Type it like 04/23/1980 (month first), April 23 1980 or 1980-04-23.')
    return born.isoformat()


def birthday_as(profile, how='words'):
    """Your date of birth written for a reader: 'words' (23 April 1980, for letters), 'iso' (1980-04-23), 'mdy' (04/23/1980)
    or 'dmy' (23/04/1980). 'local' is month first in the US, day first elsewhere."""
    if not profile.get('birthday'):
        return ''
    year, month, day = profile['birthday'].split('-')
    how = ('mdy' if profile.get('place') in laws.US_PLACES else 'dmy') if how == 'local' else how
    return {'iso': profile['birthday'], 'mdy': month + '/' + day + '/' + year, 'dmy': day + '/' + month + '/' + year,
            'words': str(int(day)) + ' ' + MONTHS[int(month) - 1].title() + ' ' + year}[how]


def own_emails(profile):
    return [address.strip() for address in [profile.get('email') or ''] + str(profile.get('email2') or '').split(',') if address.strip()]


LEGAL = {'inc', 'llc', 'ltd', 'pty', 'limited', 'co', 'corp', 'corporation', 'lp', 'llp', 'plc', 'gmbh', 'bv', 'sa', 'and', 'its', 'the', 'of', 'subsidiaries', 'affiliates', 'formerly'}


def for_broker(profile, broker):
    """With your own catch-all domain, each broker gets an address of its own, such as spokeo@optout.example.com, named after it: mail
    sold on from it names the broker that sold it. It is reply-only: the letter still finds you by the addresses brokers know."""
    if not profile.get('alias_domain'):
        return profile
    words = [w for w in re.findall(r'[a-z0-9]+', str(broker.get('name', '')).lower().replace('.', '')) if w not in LEGAL]
    local = '-'.join(words[:3])[:40].strip('-') or 'broker'
    return {**profile, 'email': local + '@' + profile['alias_domain'], 'email2': ', '.join(lookup_emails(profile)), 'reply_only': True}


def lookup_emails(profile):
    """The addresses a broker is given to find you by. A mailbox made only for these requests is never one of them:
    no broker can hold it, and listing it would hand them a new address tied to your name."""
    return own_emails({'email2': profile['email2']}) if profile.get('reply_only') and profile.get('email2') else own_emails(profile)


def reply_only_note(profile):
    return ('I am writing from ' + profile['email'] + ', an address I use only for privacy requests. It is not in your records; '
            'please do not add it to them or link it to me, and use it only to reply to this request.') if profile.get('reply_only') else ''


DROP_TIP = ('You live in California, so use the state\'s own free service as well: DROP, at https://privacy.ca.gov/drop/ . One request there reaches every data broker '
            'registered in California, and they have to check it again at least every 45 days. It asks for your name, date of birth and ZIP code. '
            'This tool still covers brokers registered elsewhere, and it reads and answers what brokers write back.')


MORE = [(('california',), DROP_TIP),  # more than brokers: each step is free, and each line was read on the official page it links to
        (('california',), 'Turn on Global Privacy Control in your browser; Brave, DuckDuckGo and Firefox have it built in. California says covered businesses must honour it as your request not to sell or share your data. https://oag.ca.gov/privacy/ccpa/gpc'),
        (('new_jersey',), 'Turn on Global Privacy Control in your browser; Brave, DuckDuckGo and Firefox have it built in. Since 15 July 2025, a company that sells personal data or uses it for targeted advertising must let New Jersey consumers opt out through a user-selected universal opt-out mechanism (N.J.S.A. 56:8-166.11(b)(1), six months after the Act took effect on 15 January 2025). https://pub.njleg.gov/bills/2022/PL23/266_.HTM'),
        (laws.US_PLACES, 'Stop sales calls: the National Do Not Call Registry is free and never expires. Register online, or by phone from the number you want listed. It does not stop scammers. https://consumer.ftc.gov/articles/national-do-not-call-registry-faqs'),
        (laws.US_PLACES, 'Freeze your credit: free at Equifax, Experian and TransUnion, each one separately. Nobody can open a new credit account in your name until you lift it. https://consumer.ftc.gov/articles/credit-freezes-and-fraud-alerts'),
        (laws.US_PLACES, 'Identity stolen? Report it to the FTC and get a free recovery plan with the letters already filled in. https://consumer.ftc.gov/articles/what-know-about-identity-theft'),
        (('quebec', 'canada_other'), 'Stop sales calls: the National Do Not Call List is free and your number stays on it permanently. Telemarketers get 31 days to comply; charities, political parties and pollsters are exempt. https://lnnte-dncl.gc.ca/en'),
        (('quebec', 'canada_other'), 'See what the credit bureaus hold on you: the report is free from both Equifax and TransUnion. https://www.canada.ca/en/financial-consumer-agency/services/credit-reports-score/order-credit-report.html'),
        (('uk',), 'Stop sales calls: register your landline or mobile with the Telephone Preference Service, free of charge. https://ico.org.uk/for-the-public/nuisance-calls/'),
        (('uk',), 'Stop addressed marketing mail: the Mailing Preference Service is free and takes up to three months to work fully. It does not cover mail to "The Occupier". https://www.mpsonline.org.uk/'),
        (('australia',), 'Stop telemarketing calls: register your personal phone, mobile or fax number on the Do Not Call Register. It is free, and telemarketers have 30 days to stop. Registered charities may still call, and it does not stop scams or SMS marketing. https://www.donotcall.gov.au/consumers/faqs-for-consumers/'),
        (('australia',), 'See what the credit reporting bodies hold on you: each must give you your credit report free once every 3 months. https://www.oaic.gov.au/privacy/your-privacy-rights/credit-reporting/access-your-credit-report'),
        (('australia',), 'Victim of fraud, or likely to be? Ask a credit reporting body to ban your credit report. The ban lasts 21 days and can be extended. https://www.oaic.gov.au/privacy/your-privacy-rights/credit-reporting/fraud-and-your-credit-report'),
        (('australia',), 'Identity stolen? IDCARE, the national identity and cyber support service, helps individuals free of charge. https://www.idcare.org/'),
        (('india',), 'Choose which sales calls and messages can reach you: register your preference with TRAI\'s Customer Preference Registration Facility by SMS or a call to 1909, or through an app TRAI has approved. You can pick categories, times of day and days of the week. https://trai.gov.in/preference-registration'),
        (('india',), 'See what the credit bureaus hold on you: under the Reserve Bank of India\'s directions, each of the four credit information companies (CRIF, Equifax, Experian and TransUnion CIBIL) must give you one free full credit report, with your credit score, once a year (January to December), and show the link for it on its home page: https://rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12926'),
        (('turkey',), 'Planning to take a refusal to the Board? Under the Communiqué on applications to the data controller (Article 5), an email counts only if it comes from an address you gave the company before and it holds on file; otherwise send the request in writing, by registered email (KEP), or with a secure electronic or mobile signature. Article 5(2) also asks for your T.C. identity number (or, for a foreigner, nationality and passport number) and an address for notices, which this tool\'s letters leave out. https://www.resmigazete.gov.tr/eskiler/2018/03/20180310-6.htm'),
        (('eu',), 'Any organisation, not only a broker, has one month to answer a deletion request (two more for a complex one) and cannot charge for an ordinary one. No answer? Complain to your data protection authority: https://www.edpb.europa.eu/about-edpb/about-edpb/members_en')]


def more(state):
    return [text for places, text in MORE if need_profile(state)['place'] in places]


def need_profile(state):
    if not state.get('profile'):
        raise errors.Oops('Tell me who you are first: run "setup".')
    return state['profile']


def law_of(state):
    return laws.PLACES[need_profile(state)['place']][1]
