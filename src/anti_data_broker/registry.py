"""The broker list: official registries and reviewed reports, merged into one entry per company. Beside it, never in it:
the companies that are not data brokers (read_platforms)."""

import csv
import hashlib
import io
import json
import re
import urllib.error
import urllib.request
from pathlib import Path

from . import VERSION, addresses, brokerlists, clock, errors, laws, storage


REGISTRY_URL = 'https://cppa.ca.gov/data_broker_registry/registry.csv'


def rows_of(text, columns):
    """Split a registry CSV into the rows under its heading and where each column is: `columns` holds one test per
    column, run on the lowercased heading. The heading is the first of the top rows where every test finds a column,
    since an export may open with a line or two about itself (Texas: "Record Name:", "Exported On:")."""
    rows = list(csv.reader(io.StringIO(text.lstrip('\ufeff'))))
    if not rows:
        raise errors.Oops('The registry file is empty.')
    for at, row in enumerate(rows[:10]):
        header = [' '.join(h.lower().split()) for h in row]
        found = [next((index for index, title in enumerate(header) if test(title)), None) for test in columns]
        if None not in found:
            return rows[at + 1:], found
    raise errors.Oops('The registry changed its columns. Nothing was imported.')


def cell(row, index):
    return row[index].strip() if index < len(row) else ''


def reader(prefix, source, good, columns, rights_of):
    """One reader for every registry. Nothing is invented: a row without a proper number and a name is skipped.
    `columns` finds the number, name, email, website and rights headings, in that order."""
    def read(text):
        (rows, at), brokers = rows_of(text, columns), {}
        for row in rows:
            number, name, mail, site, rights = (cell(row, index) for index in at)
            if good(number) and name.split():
                brokers[prefix + number.lower()] = {'name': ' '.join(addresses.printable(name).split())[:200], 'email': addresses.clean_email(mail), 'website': site[:300], 'rights_url': rights_of(rights, site[:300]), 'source': source}
        return brokers
    return read


def page_or_site(rights, site):
    return rights[:300] if addresses.web_address(rights[:300]) else site


read_registry = reader('ca-', 'california registry', str.isdigit, [lambda h: h.startswith('broker id'), lambda h: h.startswith('data broker name'), lambda h: 'primary contact email' in h,
                       lambda h: h.startswith('data broker primary website') and 'exercise' not in h, lambda h: 'how consumers can exercise' in h], lambda rights, site: rights.split()[0][:300] if rights else '')
read_oregon = reader('or-', 'oregon registry', re.compile(r'[A-Za-z]+-\d+').fullmatch, ['license no.'.__eq__, 'facility name'.__eq__, 'opt out email'.__eq__, 'opt out website'.__eq__, 'opt out other methods'.__eq__], page_or_site)
read_texas = reader('tx-', 'texas registry', str.isdigit, ['registration number'.__eq__, 'full legal name'.__eq__, 'data broker email address'.__eq__, 'website'.__eq__, 'consumer rights link'.__eq__], page_or_site)


# Every place the list comes from. Each is an official public registry: a company is on this list because a
# government record says it is a data broker, never because a program guessed. Earlier sources win when the same
# company is registered in more than one place. To add a registry, add a reader above and one line here.
#
# "url" is set only where the registry's website allows programs to fetch the file. Oregon's website asks
# programs not to fetch from it, and Texas offers its list only as a download from a web page, so a person
# downloads those two from the official page and runs:  update-list --from or=file.csv --from tx=file.csv
SOURCES = [
    {'key': 'ca', 'name': 'California Privacy Protection Agency data broker registry', 'page': 'https://cppa.ca.gov/data_broker_registry/', 'url': REGISTRY_URL, 'read': read_registry, 'least': 100},
    {'key': 'or', 'name': 'Oregon Division of Financial Regulation data broker registry', 'page': 'https://dfr.oregon.gov/business/licensing/data-broker-registry', 'url': '', 'read': read_oregon, 'least': 50},
    {'key': 'tx', 'name': 'Texas Secretary of State data broker registry', 'page': 'https://texas-sos.appianportalsgov.com/data-broker-registry', 'url': '', 'read': read_texas, 'least': 50},
]
REGISTRY_CREDIT = ('Official registries: ' + '; '.join(source['name'] for source in SOURCES) + '.\n'
                   'Additional sources: reviewed international broker reports.')
BUNDLED_LIST = storage.DATA / 'brokers.json'
MORE_LIST, APPS_LIST = storage.DATA / 'more_brokers.json', storage.DATA / 'platforms.json'


def own_lists():
    """The other lists of reported brokers: our_brokers.json, and any added to index.json. They win over more_brokers.json."""
    return brokerlists.extra('reported') if MORE_LIST.parent == brokerlists.shipped_dir() else []  # a test's own list stands alone


def shipped():
    """A fingerprint of the broker lists in use: the ones shipped with this copy, or newer ones downloaded from GitHub. An update,
    or a newer list pulled, changes it."""
    files = [brokerlists.path(file) for file in (BUNDLED_LIST, MORE_LIST)] + own_lists()
    return hashlib.sha256(b'\0'.join(file.read_bytes() if file.exists() else b'' for file in files)).hexdigest()[:16]


def name_key(name):
    """A company name boiled down, so "Acme Data, Inc." and "ACME DATA LLC" are seen as the same company."""
    text = re.sub(r'\bd/?b/?a\b.*$', '', str(name).lower())
    text = re.sub(r'[^a-z0-9 ]', ' ', text)
    text = re.sub(r'\b(?:inc|incorporated|llc|corp|corporation|co|company|ltd|limited|lp|llp|plc|gmbh|bv|the)\b', ' ', text)
    return ' '.join(text.split())


# The legal forms name_key drops, by the kind of company each makes: "Atlas Data, Inc." and "Atlas Data GmbH" boil down
# alike, and are two companies in two countries.
LEGAL_FORMS = {'inc': 'us', 'incorporated': 'us', 'llc': 'us', 'corp': 'us', 'corporation': 'us', 'co': 'us', 'company': 'us', 'lp': 'us', 'llp': 'us',
               'ltd': 'uk', 'limited': 'uk', 'plc': 'uk', 'gmbh': 'de', 'bv': 'nl'}
# Domains many companies share, so naming the same one says nothing about being one company.
SHARED_DOMAINS = {'gmail.com', 'outlook.com', 'hotmail.com', 'yahoo.com', 'onetrust.com'}


def legal_forms(name):
    """The kinds of company a name's legal form says it is, if it says: {'us'} for "Atlas Data, Inc.", {'de'} for "Atlas Data GmbH"."""
    text = re.sub(r'[^a-z0-9 ]', ' ', re.sub(r'\bd/?b/?a\b.*$', '', str(name).lower()))
    return {LEGAL_FORMS[word] for word in text.split() if word in LEGAL_FORMS}


def domains(entry):
    """The domains an entry names in its address, website and rights page, each as the name a company registers:
    privacy.atlas.example.com and atlas.example.com are both example.com's, and shop.example.co.uk is example.co.uk."""
    out = set()
    for value in (entry.get('email'), entry.get('website'), entry.get('rights_url')):
        for part in re.split(r'[;,\s]+', str(value or '').lower()):
            labels = [label for label in (part.rpartition('@')[2] if '@' in part else re.sub(r'^[a-z]+://', '', part).split('/')[0]).split('.') if label]
            size = 3 if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in ('co', 'com', 'org', 'net', 'ac', 'gov') else 2
            if len(labels) >= size:
                out.add('.'.join(labels[-size:]))
    return out - SHARED_DOMAINS


def one_company(first, other):
    """Whether `other`, whose name boils down like `first`'s, is the same company: then it gets no letter of its own, and
    `first`'s letter may go to the address `other` lists. A wrong yes sends one company's letter, with the person's name
    and lookup details, to another company's mailbox (issue 112). A wrong no sends one company two letters, each to an
    address it registered itself. On the lists today, 19 entries share a name with an earlier one and no domain: a
    parent's address, a privacy-request service's, an older domain."""
    # Kept apart only when the legal forms say two countries' companies and no domain joins them: a shared domain alone
    # would split all 19, and their letters already reach the right company.
    a, b = legal_forms(first['name']), legal_forms(other['name'])
    return not a or not b or bool(a & b) or bool(domains(first) & domains(other))


def fetch(url, known=None):
    """Download a registry politely: say who is asking, and tell the server what we already have so an
    unchanged file costs it nothing. Returns (None, known) when the file has not changed."""
    headers = {'Accept': 'text/csv,*/*', 'User-Agent': 'anti_data_broker/' + VERSION + ' (public registry list updater)'}
    for field, header in (('etag', 'If-None-Match'), ('last_modified', 'If-Modified-Since')):
        if known and known.get(field):
            headers[header] = known[field]
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as response:  # nosec B310
            text = response.read(16 * 1024 * 1024).decode('utf-8', 'replace')
            return text, {'etag': response.headers.get('ETag') or '', 'last_modified': response.headers.get('Last-Modified') or ''}
    except urllib.error.HTTPError as problem:
        if problem.code == 304:
            return None, known
        raise


def read_more(problems=None):
    """Companies on no registry. A reported broker needs a name, a way to reach it, and evidence. One that holds people of one place says so in "only"; nobody living elsewhere writes to it.
    One that sells the contact details of people at work says so with "business": nobody writes to it unless they turn that on (issue #94).
    An entry that is left out is named in `problems`, when one is given, so a bad line in the list is seen instead of vanishing silently."""
    brokers = {}
    lists = [(brokerlists.path(MORE_LIST), 'brokers', 'more-', 'reported, with evidence')] + [(file, 'brokers', 'more-', 'reported, with evidence') for file in own_lists()]
    for file, group, prefix, source in lists:
        for entry in json.loads(file.read_text(encoding='utf-8')).get(group, []) if file.exists() else []:
            name, email = ' '.join(addresses.printable(entry.get('name', '')).split()), addresses.clean_email(entry.get('email'))
            if name_key(name) and (email or addresses.web_address(entry.get('rights_url')) or addresses.web_address(entry.get('website'))) and addresses.web_address(entry.get('evidence')):
                brokers[prefix + name_key(name).replace(' ', '-')] = {'name': name[:200], 'email': email, 'website': str(entry.get('website') or '')[:300], 'rights_url': str(entry.get('rights_url') or '')[:300], 'source': source,
                                                                    **({'only': sorted(set(entry['only']) & set(laws.PLACES))} if entry.get('only') else {}), **({'business': True} if entry.get('business') is True else {})}
            elif problems is not None:
                if not name_key(name):
                    reason = 'it has no name'
                elif not (email or addresses.web_address(entry.get('rights_url')) or addresses.web_address(entry.get('website'))):
                    reason = 'it has no way to reach it (no email, rights_url or website)'
                else:
                    reason = 'its evidence is not a web address'
                problems.append(source + ': left out ' + (name or 'an unnamed entry') + ' because ' + reason)
    return brokers


# The links a company that is not a data broker can have, in the order they are shown: its key in the list, and the words on the link.
PLATFORM_LINKS = (('policy_url', 'Privacy policy'), ('rights_url', 'Privacy requests'), ('opt_out_url', 'Opt out'), ('export_url', 'Download your data'), ('delete_url', 'Delete your account'))


def read_platforms():
    """Companies that are not data brokers but may hold your data: social media, shops and big tech. Their own privacy
    pages are shown, and that is all: they are never on the broker list, so nothing is ever written to them. Read from
    the list in use at every look. An entry with no name or no https:// link is left out."""
    found = {}
    for file in [brokerlists.path(APPS_LIST)] + brokerlists.extra('platforms'):
        for entry in json.loads(file.read_text(encoding='utf-8')).get('platforms', []) if file.exists() else []:
            if not isinstance(entry, dict):
                continue
            https = lambda key: url if (url := addresses.web_address(entry.get(key))).lower().startswith('https://') else ''
            name = ' '.join(addresses.printable(entry.get('name', '')).split())[:200]
            links = [[label, https(key)] for key, label in PLATFORM_LINKS if https(key)]
            if name_key(name) and links:
                found[name_key(name)] = {'name': name, 'website': https('website'), 'email': addresses.clean_email(entry.get('email')), 'links': links}
    return sorted(found.values(), key=lambda company: company['name'].lower())


def gather(old=None, fetcher=None, conditional=True, files=None):
    """Build the list from every source. A source that fails, or comes back nearly empty, keeps what it had
    last time, so one broken registry never empties the list. `files` gives a downloaded file for a source
    that is refreshed by hand. Returns the list and what went wrong."""
    old, fetcher, files = old or {}, fetcher or fetch, files or {}
    old_brokers, old_sources = old.get('brokers') or {}, old.get('sources') or {}
    brokers, sources, problems = {}, {}, []
    for source in SOURCES:
        key = source['key']
        kept = {k: dict(v) for k, v in old_brokers.items() if k.startswith(key + '-')}
        known = old_sources.get(key) or {}
        seen, captured = known, known.get('captured', '')
        try:
            if key in files:
                found, captured = source['read'](Path(files[key]).read_text(encoding='utf-8-sig', errors='replace')), clock.day(clock.now())
            elif source['url']:
                text, seen = fetcher(source['url'], known if conditional and kept else None)
                found = kept if text is None else source['read'](text)
            else:
                found = kept  # refreshed by hand; nothing is fetched
            if found is not kept and len(found) < source['least']:
                raise errors.Oops('it returned only ' + str(len(found)) + ' brokers')
        except Exception as problem:
            problems.append(source['name'] + ': ' + (str(problem) or type(problem).__name__)[:160])
            found, seen, captured = kept, known, known.get('captured', '')
        brokers.update(found)
        sources[key] = {'name': source['name'], 'page': source['page'], 'url': source['url'], 'brokers': len(found),
                        'etag': (seen or {}).get('etag', ''), 'last_modified': (seen or {}).get('last_modified', ''), 'captured': captured}
    brokers.update(read_more(problems))
    # The same company registered in two places is written to once. The first source to list it keeps it. A name alone does
    # not make two entries one company: one_company decides, and companies it keeps apart each keep their own letter.
    order, first, aliases = [source['key'] for source in SOURCES] + ['more'], {}, corrections().get('same', {})
    for key in sorted(brokers, key=lambda k: (order.index(k.split('-')[0]) if k.split('-')[0] in order else len(order), k)):
        broker = brokers[key]
        broker.pop('same_as', None)
        name = name_key(broker['name']) or key
        same = next((kept for kept in first.get(name, []) if one_company(brokers[kept], broker)), key)
        if same == key:
            first.setdefault(name, []).append(key)
        # A registry's typo can hide the same company from the name match; "same" in more_brokers.json says so by hand.
        alias = str((aliases.get(key) or {}).get('as', ''))
        if alias in brokers and alias != key and not brokers[alias].get('same_as'):
            same = alias
            first[name] = [alias if kept == key else kept for kept in first[name]]  # later entries with this name point at the company, not at this copy
        if same != key:
            broker['same_as'] = same
    return {'brokers': brokers, 'sources': sources}, problems


def corrections():
    """What people found when a registry was wrong, kept in more_brokers.json: "dead", "found", "same" and "left_out".
    Our own lists may also have "pages": the page a broker really takes requests at, where the registries name an old or a general one,
    and "domains": other domains a broker answers from, such as the one of its old name, as its own pages show.
    Those in our own lists are added and win, and a broker of our own is not left out because more_brokers.json says so."""
    file = brokerlists.path(MORE_LIST)
    out = json.loads(file.read_text(encoding='utf-8')) if file.exists() else {}
    for file in own_lists():
        own = json.loads(file.read_text(encoding='utf-8'))
        kept = {'more-' + name_key(b.get('name', '')).replace(' ', '-') for b in own.get('brokers') or []}
        out['left_out'] = {key: why for key, why in (out.get('left_out') or {}).items() if key not in kept}
        for group in ('dead', 'found', 'same', 'left_out', 'pages', 'domains'):
            out[group] = {**(out.get(group) or {}), **(own.get(group) or {})}
    return out


def check_lists(folder):
    """A set of lists downloaded from GitHub, before it is used: each in the shape its kind needs, and the registry list
    not cut short, so a broken edit never empties anyone's list. Raises errors.Oops to refuse the set."""
    index = brokerlists.read_index(folder)
    for name, entry in index['files'].items():
        data = json.loads((Path(folder) / name).read_text(encoding='utf-8'))
        group = {'registries': 'brokers', 'reported': 'brokers', 'platforms': 'platforms'}[entry['kind']]
        if not isinstance(data, dict) or not isinstance(data.get(group), dict if entry['kind'] == 'registries' else list):
            raise errors.Oops(name + ' on GitHub is not a ' + entry['kind'] + ' list. The lists in use were kept.')
        if entry['kind'] == 'registries':
            now = brokerlists.path(BUNDLED_LIST)
            before = len(json.loads(now.read_text(encoding='utf-8')).get('brokers') or {}) if now.exists() else 0
            if len(data['brokers']) < before // 2:
                raise errors.Oops(name + ' on GitHub has ' + str(len(data['brokers'])) + ' entries, under half of the ' + str(before) + ' in use. The lists in use were kept.')


def designated(listed):
    """The one address a company is written to, out of every working address the registries list for it.
    `listed` holds (registry, address) pairs, the company's own entry first: 'ca' is California's "primary contact
    email address", 'or' is Oregon's "opt out email", 'tx' is Texas's "data broker email address". Dead addresses
    are already left out, and the list is empty when none is left.
    Oregon's is the only one a registry asks for as the place to send an opt-out, so it wins, unless the company
    wrote another department's mailbox there (accounts, billing, sales, tax). Otherwise the first one listed."""
    for registry, address in listed:
        if registry == 'or' and not re.search(r'account|billing|sales|tax', address.split('@')[0].lower()):
            return address
    return listed[0][1] if listed else ''


def usable(brokers):
    """One entry per company. An address in "dead" (more_brokers.json) cannot receive mail, or answers that it is not read
    for privacy requests: the company keeps the address another registry lists for it, or none, and then its form is the way in.
    A company left with no address takes the one in "found", read on its own pages; a registry address that works always wins.
    A "found" with a page and no address is a company that takes requests only there: its form is the way in.
    A registrant in "left_out" is not written to: it has closed, or its own pages show a business that does not trade people's data."""
    fixes = corrections()
    # An entry that lists no address keeps none: its registry names a page, and that page is the way in.
    dead, found = {a.lower() for a in fixes.get('dead', {})}, fixes.get('found', {})
    listed = lambda key: [(k.split('-')[0], b['email']) for k, b in [(key, brokers[key])] + [(k, b) for k, b in brokers.items() if b.get('same_as') == key] if b.get('email') and b['email'].lower() not in dead]
    out = {key: {k: designated(listed(key)) if k == 'email' and v else v for k, v in broker.items() if k != 'same_as'} for key, broker in brokers.items() if not broker.get('same_as') and key not in fixes.get('left_out', {})}
    for key, fix in found.items():
        email, page = addresses.clean_email(fix.get('email')), addresses.web_address(fix.get('rights_url'))
        if key in out and not out[key].get('email') and (email or page) and email not in dead:
            out[key].update(**({'email': email} if email else {}), **({'rights_url': page} if page else {}))
    for key, fix in (fixes.get('pages') or {}).items():
        if key in out and addresses.web_address(fix.get('rights_url')):
            out[key]['rights_url'] = addresses.web_address(fix['rights_url'])
    for key, fix in (fixes.get('domains') or {}).items():
        if key in out:
            out[key]['domains'] = [str(d).strip().lower() for d in fix.get('domains') or ()]
    return out


def write_list(file, files=None):
    """The update-list command: rebuild brokers.json from every source and say what changed, before a release."""
    target = Path(file)
    old = json.loads(target.read_text(encoding='utf-8')) if target.exists() else {}
    new, problems = gather(old, files=files)
    if not new['brokers']:
        raise errors.Oops('No source could be reached and there is no earlier list. Nothing was written.')
    before, after = usable(old.get('brokers') or {}), usable(new['brokers'])
    added, gone = (sorted(b[key]['name'] for key in b if key not in a) for a, b in ((before, after), (after, before)))
    with open(target, 'w', encoding='utf-8', newline='\n') as out:  # the same bytes on every system, so the file only changes when a registry does
        out.write(json.dumps({'credit': REGISTRY_CREDIT, **new}, indent=1, ensure_ascii=False, sort_keys=True) + '\n')
    if target.parent == brokerlists.shipped_dir():
        brokerlists.write_index()
    line = 'Broker list: ' + str(len(after)) + ' brokers'
    if added or gone:
        line += ', ' + str(len(added)) + ' new, ' + str(len(gone)) + ' gone'
    return {'brokers': len(after), 'with_email': sum(1 for b in after.values() if b['email']), 'listed_twice': len(new['brokers']) - len(after),
            'new': added, 'gone': gone, 'problems': problems, 'line': line}
