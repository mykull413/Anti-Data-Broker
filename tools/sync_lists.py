"""Bring the reported brokers up to date with the project this one is a fork of. The weekly "Broker lists" job on GitHub runs it:

  py tools/sync_lists.py safe     take only what can stop a letter: companies they took off, dead addresses, companies left out
  py tools/sync_lists.py all      take everything; the job puts this in a pull request, for a person to approve

It reads their more_brokers.json and changes ours, then rebuilds brokers.json (from the registry entries it already has:
no registry is asked) and index.json. Nothing of theirs is run, and every entry is checked and cut down to the fields
this program knows. our_brokers.json is never changed. It holds what is kept here: our own "brokers" and corrections,
which win over theirs, and "not_taken", companies of theirs that are not wanted: {"Company name": "why"}."""

import argparse
import hashlib
import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))

from anti_data_broker import addresses, brokerlists, laws, registry  # noqa: E402

THEIRS = 'https://raw.githubusercontent.com/gary23w/f-ck_data_brokers/main/src/fuck_data_brokers/data/more_brokers.json'
PROJECT = 'https://github.com/gary23w/f-ck_data_brokers'
MOST_AT_ONCE = 20  # more letters stopped than this in one go is not a normal week: a person looks first
KEY = re.compile(r'[a-z]{2,8}(?:-[a-z0-9]+)+')
FIELDS = {'found': ('name', 'email', 'rights_url', 'checked', 'why'), 'same': ('name', 'as', 'checked', 'why'), 'left_out': ('name', 'checked', 'why')}
MAILBOXES = {'gmail.com', 'outlook.com', 'hotmail.com', 'yahoo.com', 'icloud.com', 'proton.me', 'protonmail.com', 'aol.com', 'gmx.de', 'gmx.net', 'web.de', 'mail.com'}


class Refused(Exception):
    pass


def fetch(url=THEIRS):
    asked = urllib.request.Request(url, headers={'User-Agent': 'anti_data_broker (weekly list check)'})
    with urllib.request.urlopen(asked, timeout=60) as answer:  # nosec B310: https to GitHub only
        return json.loads(answer.read(32 * 1024 * 1024).decode('utf-8'))


def broker_key(name):
    return 'more-' + registry.name_key(name).replace(' ', '-')


def plain(value, most=1000):
    return ' '.join(addresses.printable(value).split())[:most] if isinstance(value, str) else ''


def clean_broker(entry):
    """One of their brokers with only the fields this program knows, or a Refused that says why not."""
    if not isinstance(entry, dict) or not registry.name_key(plain(entry.get('name'))):
        raise Refused('it has no name')
    out = {key: plain(entry[key]) for key in ('name', 'email', 'website', 'rights_url', 'evidence') if entry.get(key)}
    if 'email' in out and addresses.clean_email(out['email']) != out['email'].lower():
        raise Refused('its email address is not one')
    for key in ('website', 'rights_url', 'evidence'):
        if key in out and not re.fullmatch(r'https?://[^\s"<>`|]+', out[key]):
            raise Refused('its ' + key + ' is not a web address')
    if not out.get('evidence', '').startswith('https://'):
        raise Refused('its evidence is not an https page')
    if not (out.get('email') or out.get('rights_url') or out.get('website')):
        raise Refused('it has no way to reach it')
    if entry.get('only'):
        known = [place for place in entry['only'] if place in laws.PLACES]  # an empty "only" would mean everyone, so never that
        if not known:
            raise Refused('it is only for places this program has no letter for yet: ' + plain(', '.join(map(str, entry['only'])), 200))
        out['only'] = known
    if entry.get('business') is True:
        out['business'] = True
    out['checked'] = plain(entry.get('checked'), 10)
    return out


def clean(theirs, registered, not_taken=()):
    """Their whole list in our shape, and what was not taken with the reason."""
    if not isinstance(theirs, dict) or not isinstance(theirs.get('brokers'), list):
        raise SystemExit('Their list is not in the shape it was. Nothing was changed.')
    unwanted = {registry.name_key(name) for name in not_taken}
    out, problems = {'brokers': {}, 'looked_at': [plain(n, 200) for n in theirs.get('looked_at', []) if plain(n)], 'dead': {}, 'found': {}, 'same': {}, 'left_out': {}}, []
    for entry in theirs['brokers']:
        name = plain(entry.get('name')) if isinstance(entry, dict) else ''
        try:
            good = clean_broker(entry)
            if registry.name_key(name) in unwanted:
                raise Refused('it is in "not_taken" in our_brokers.json')
            out['brokers'].setdefault(broker_key(name), good)
        except Refused as why:
            problems.append((name or 'An unnamed entry', str(why)))
    for address, why in (theirs.get('dead') or {}).items():
        if addresses.clean_email(address) == address.lower():
            out['dead'][address] = plain(why)
    ours = lambda key: key.startswith('more-') or key in registered
    for group, fields in FIELDS.items():
        for key, entry in (theirs.get(group) or {}).items():
            if not KEY.fullmatch(key) or not isinstance(entry, dict) or not ours(key) or group == 'same' and not ours(str(entry.get('as'))):
                continue  # about a registration our registry lists no longer have
            if registry.name_key(plain(entry.get('name'))) in unwanted:
                continue
            good = {field: plain(entry[field]) for field in fields if entry.get(field)}
            if group == 'found' and (good.get('email') and addresses.clean_email(good['email']) != good['email'].lower() or good.get('rights_url') and not addresses.web_address(good['rights_url'])):
                problems.append((good.get('name', key), 'the address found for it is not one'))
                continue
            out[group][key] = good
    return out, problems


def index(mine):
    return {**mine, 'brokers': {broker_key(b['name']): b for b in mine['brokers']}}


def same_letter(a, b):
    """Two entries that send the same letter to the same place for the same people: only the notes differ."""
    return all(a.get(key) == b.get(key) for key in ('name', 'email', 'website', 'rights_url', 'only', 'business'))


def merge(mine, theirs, own, everything):
    """Our list after taking theirs: all of it, or only what can stop a letter and never start or redirect one.
    Returns (the list, what changed). `own` holds the keys our_brokers.json decides, where theirs changes nothing."""
    new, changes = {'about': mine['about'], **{k: dict(mine[k]) for k in ('brokers', 'dead', 'found', 'same', 'left_out')}, 'looked_at': theirs['looked_at']}, []
    for group in ('brokers', 'dead', 'found', 'same', 'left_out'):
        have, want = mine[group], theirs[group]
        for key in have:
            if key not in want and (everything or group == 'brokers'):
                del new[group][key]
                changes.append((group, 'gone', key, have[key], None))
        for key, entry in want.items():
            before = have.get(key)
            if before == entry:
                continue
            notes = key in own or before is not None and (group in ('dead', 'left_out') or group == 'brokers' and same_letter(before, entry))
            if everything or notes or group in ('dead', 'left_out'):
                new[group][key] = entry
                changes.append((group, 'notes' if notes else 'changed' if before is not None else 'new', key, before, entry))
    order = {group: {key: n for n, key in enumerate(theirs[group])} for group in ('brokers', 'dead', 'found', 'same', 'left_out')}
    for group, places in order.items():  # their order, so the file reads like theirs; what only we still have comes last
        new[group] = dict(sorted(new[group].items(), key=lambda item: places.get(item[0], len(places))))
    return new, changes


def stops(changes):
    return [c for c in changes if (c[0], c[1]) in (('brokers', 'gone'), ('dead', 'new'), ('left_out', 'new'))]


def write(new, folder):
    data = {**new, 'brokers': list(new['brokers'].values())}
    data = {key: data[key] for key in ('about', 'brokers', 'looked_at', 'dead', 'found', 'same', 'left_out')}
    (folder / 'more_brokers.json').write_bytes((json.dumps(data, indent=1, ensure_ascii=False) + '\n').encode('utf-8'))


def rebuild(folder):
    """brokers.json holds a copy of the reported brokers, joined to the registries' entries: build it again from the
    registry entries it has, then the index."""
    file = folder / 'brokers.json'
    old = json.loads(file.read_text(encoding='utf-8'))
    new, problems = registry.gather(old, fetcher=lambda url, known: (None, known))
    if problems:
        raise SystemExit('The list could not be built: ' + '; '.join(problems))
    file.write_bytes((json.dumps({'credit': registry.REGISTRY_CREDIT, **new}, indent=1, ensure_ascii=False, sort_keys=True) + '\n').encode('utf-8'))
    brokerlists.write_index(folder)


def flags(key, entry, before, listed):
    """What a person should look at twice before approving one broker."""
    out, mail = [], addresses.email_domain(entry.get('email', ''))
    if mail in MAILBOXES:
        out.append('free mailbox, not the company\'s own')
    elif mail and not registry.domains({'email': entry['email']}) & registry.domains({k: entry.get(k, '') for k in ('website', 'rights_url')}):
        out.append('email is not at its website\'s domain')
    also = sorted(other for other in listed.get(entry.get('email', '').lower(), ()) if other != entry['name']) if entry.get('email') else []
    if also:
        out.append('same email as ' + also[0])
    if before and before.get('email', '') != entry.get('email', ''):
        out.append('EMAIL CHANGED from ' + (before.get('email') or 'none'))
    return out


def cell(text, most=300):
    """Their text as plain words in a Markdown table: no links, no mentions, no markup."""
    text = re.sub(r'[`|<>\[\]*_#\\]', ' ', plain(str(text), most))
    return text.replace('@', '@\u200b').replace('://', ':/\u200b/')


def code(text):
    return '`' + re.sub(r'[`|]', '', plain(text, 300)) + '`' if text else ''


def where(entry):
    places = entry.get('only')
    if not places:
        return 'everyone'
    us = [p for p in places if p in laws.US_PLACES]
    rest = [p for p in places if p not in laws.US_PLACES]
    return cell(', '.join((['US'] if 'us_other' in places else us) + rest))


def report(changes, problems, listed, everything):
    """What changed, for the commit message or the pull request."""
    out = []
    rows = [c for c in changes if c[0] == 'brokers' and c[1] in ('new', 'changed')]
    for kind, title in (('new', 'New brokers'), ('changed', 'Brokers whose details changed')):
        some = [c for c in rows if c[1] == kind]
        if some:
            odd = {c[2]: flags(c[2], c[4], c[3], listed) for c in some}
            some.sort(key=lambda c: (not odd[c[2]], c[4]['name'].lower()))
            out += ['### ' + title + ' (' + str(len(some)) + ')', '', '| Company | Email | Website | Evidence | Written to from | Look twice |', '|---|---|---|---|---|---|']
            out += ['| ' + ' | '.join([cell(e['name']) + (' (work contacts)' if e.get('business') else ''), code(e.get('email', '')) or 'its form', code(e.get('website', '')),
                                       '[page](' + re.sub(r'[()]', lambda m: '%' + format(ord(m.group(0)), 'X'), e['evidence']) + ')', where(e), cell('; '.join(odd[key]))]) + ' |' for _, _, key, _, e in some] + ['']
    words = {('brokers', 'gone'): 'Taken off the list', ('dead', 'new'): 'Addresses that no longer work', ('dead', 'gone'): 'Addresses that work again', ('left_out', 'new'): 'Left out: nobody writes to them',
             ('left_out', 'gone'): 'No longer left out', ('found', 'new'): 'Addresses found for registered companies', ('found', 'changed'): 'Addresses found for registered companies, changed',
             ('found', 'gone'): 'Found addresses withdrawn', ('same', 'new'): 'Two entries that are one company', ('same', 'changed'): 'Two entries that are one company, changed', ('same', 'gone'): 'No longer treated as one company'}
    for what, title in words.items():
        some = [c for c in changes if c[:2] == what]
        if some:
            out += ['### ' + title + ' (' + str(len(some)) + ')', '']
            for group, _, key, before, entry in some:
                it = entry if entry is not None else before
                detail = it if isinstance(it, dict) else {'why': it}
                name = code(key) if group == 'dead' else cell(detail.get('name', key)) + ' (' + code(key) + ')'
                out.append('- ' + name + ''.join(' ' + code(detail[f]) for f in ('as', 'email', 'rights_url') if group != 'brokers' and detail.get(f)) + (': ' + cell(detail['why']) if detail.get('why') else ''))
            out.append('')
    notes = [c for c in changes if c[1] == 'notes']
    if notes:
        out += [str(len(notes)) + ' more changed only in notes or dates, or are decided by our own list.', '']
    if everything and problems:
        out += ['<details><summary>Not taken (' + str(len(problems)) + ')</summary>', ''] + ['- ' + cell(name) + ': ' + cell(why) for name, why in problems] + ['', '</details>', '']
    return '\n'.join(out)


def run(mode, theirs, folder=None):
    """Change the lists in `folder`. Returns (whether anything changed, what changed in words, a mark of the proposal)."""
    folder = Path(folder or brokerlists.shipped_dir())
    read = lambda name: json.loads((folder / name).read_text(encoding='utf-8'))
    mine, own, registered = read('more_brokers.json'), read('our_brokers.json'), read('brokers.json')['brokers']
    good, problems = clean(theirs, registered, own.get('not_taken') or {})
    old = index(mine)
    if len(good['brokers']) < len(old['brokers']) // 2:
        raise SystemExit('Their list has ' + str(len(good['brokers'])) + ' usable brokers, under half of our ' + str(len(old['brokers'])) + '. Nothing was changed.')
    decided = {broker_key(b['name']) for b in own.get('brokers') or []} | {key for group in FIELDS for key in own.get(group) or {}}
    new, changes = merge(old, good, decided, mode == 'all')
    if mode == 'safe' and len(stops(changes)) > MOST_AT_ONCE:
        return False, 'This would stop ' + str(len(stops(changes))) + ' letters or addresses at once, so it waits for a person.', ''
    if new == old:
        return False, '', ''
    listed = {}
    for b in list(registered.values()) + list(good['brokers'].values()):
        if b.get('email'):
            listed.setdefault(b['email'].lower(), set()).add(b['name'])
    said = report(changes, problems, listed, mode == 'all')
    write(new, folder)
    rebuild(folder)
    return True, said, hashlib.sha256(json.dumps([c[:3] + (c[4],) for c in changes], sort_keys=True).encode()).hexdigest()[:16]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('mode', choices=['safe', 'all'])
    parser.add_argument('--from', dest='file', help='a downloaded copy of their more_brokers.json, instead of asking GitHub')
    parser.add_argument('--report', help='write what changed to this file; empty when nothing did')
    args = parser.parse_args(argv)
    theirs = json.loads(Path(args.file).read_text(encoding='utf-8')) if args.file else fetch()
    changed, said, mark = run(args.mode, theirs)
    if args.report:
        text = said
        if changed and args.mode == 'all':
            text = ('The [original project](' + PROJECT + ') changed its list of reported brokers. Merging this makes everyone\'s copy write to the new ones and use the new addresses.\n\n'
                    'Check that each company is real and that its email address is its own. The tests passed on these lists.\n\n'
                    '- **Merge** to take them all.\n- **Close** to take none. You are asked again only when their list changes.\n'
                    '- To leave one out for good, add its name to `not_taken` in `our_brokers.json`, then run this job again.\n\n' + said)
            if len(text) > 60000:  # GitHub's limit is 65,536 characters
                text = text[:60000].rsplit('\n', 1)[0] + '\n\nThe rest is in the Files changed tab.\n'
            text += '\n<!-- lists ' + mark + ' -->\n'
        Path(args.report).write_text(text if changed else '', encoding='utf-8', newline='\n')
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    print(said or 'Nothing to change.')


if __name__ == '__main__':
    main()
