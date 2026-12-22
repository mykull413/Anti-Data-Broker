"""See what the project this one is a fork of has changed, and which of it is worth having here. Run it by hand:

  py tools/check_upstream.py                      what is new, sorted by how much it matters here
  py tools/check_upstream.py show COMMIT          one change of theirs, in full
  py tools/check_upstream.py replies              their test replies that ours reads differently, in full
  py tools/check_upstream.py take COMMIT... --why "..."    remember what was decided: it is not listed as new again
  py tools/check_upstream.py skip COMMIT... --why "..."
  py tools/check_upstream.py later COMMIT... --why "..."   listed apart, until it is taken or skipped

It only reads. Nothing of theirs is run or copied into the program: their code is compared with ours piece by piece
(a function, or a named rule), and the replies in their tests are read as text and given to our own reply reader. What
was decided is kept in tools/upstream.json. Their broker lists are not looked at here: tools/sync_lists.py does those."""

import argparse
import ast
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'src'))

from anti_data_broker import replies  # noqa: E402

THEIRS = 'https://github.com/gary23w/f-ck_data_brokers.git'
REF = 'refs/theirs/main'  # a private name in this copy: no branch, and no remote is needed or changed
DECIDED = ROOT / 'tools' / 'upstream.json'
REPORT = ROOT / 'build' / 'upstream-report.md'
CODE, OURS, TESTS = 'src/fuck_data_brokers/', 'src/anti_data_broker/', 'tests/'
SAME = {'suppressed': 'done'}  # a meaning of theirs, and what ours calls it
GROUPS = (
    ('replies', 'Replies ours reads differently', 'Their tests hold replies that our program reads another way. Look at these first: one of the two is wrong.'),
    ('easy', 'Changes to code we have not touched', 'Our copy of these pieces is still as theirs was, so the change should fit as it is.'),
    ('look', 'Changes to code we have changed too', 'We have the same piece, but ours differs. Someone has to compare them.'),
    ('new', 'Only in parts we do not have', 'New features of theirs, or parts we took out.'),
    ('have', 'Already the same here', 'Nothing to do.'),
    ('other', 'Lists, documents and tests only', 'Broker lists come through the weekly Broker lists job.'),
)


def git(*words):
    done = subprocess.run(['git', *words], cwd=str(ROOT), capture_output=True)
    if done.returncode:
        sys.exit('git ' + words[0] + ' failed: ' + done.stderr.decode('utf-8', 'replace').strip()[:300])
    return done.stdout.decode('utf-8', 'replace')


class Files:
    """Files as they were in any commit, through one git process: hundreds are read."""

    def __init__(self):
        self.run = subprocess.Popen(['git', 'cat-file', '--batch'], cwd=str(ROOT), stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.kept = {}

    def read(self, commit, path):
        name = commit + ':' + path
        if name not in self.kept:
            self.run.stdin.write((name + '\n').encode('utf-8'))
            self.run.stdin.flush()
            head = self.run.stdout.readline().split()
            if head[-1] == b'missing':
                self.kept[name] = None
            else:
                self.kept[name] = self.run.stdout.read(int(head[2])).decode('utf-8', 'replace')
                self.run.stdout.read(1)
        return self.kept[name]

    def close(self):
        self.run.stdin.close()
        self.run.stdout.close()
        self.run.wait()


def plain(text):
    """Their words, for a screen: no control characters."""
    return ''.join(c if c.isprintable() else ' ' for c in str(text))


# --- Their code against ours, piece by piece ---------------------------------------------------------------------------

def pieces(source):
    """{name: code} for each function, method and named value of a file. Comments and layout do not count."""
    if not source:
        return {}
    try:
        tree = ast.parse(source.replace('fuck_data_brokers', 'anti_data_broker'))
    except (SyntaxError, ValueError):
        return {}
    found = {}

    def add(name, node):  # a value built up in steps (X = ..., X += ...) is one piece
        found[name] = (found[name] + '\n' if name in found else '') + ast.unparse(node)

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            add(node.name, node)
        elif isinstance(node, ast.ClassDef):
            for part in node.body:
                add(node.name + '.' + getattr(part, 'name', '(values)'), part)
        elif isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            add(', '.join(ast.unparse(t) for t in targets), node)
    return found


def compare(before, after, ours):
    """What a change of theirs to one file means here: {piece: 'have', 'easy', 'look' or 'new'}."""
    before, after, ours = pieces(before), pieces(after), pieces(ours)
    out = {}
    for name in sorted(set(before) | set(after)):
        old, new, mine = before.get(name), after.get(name), ours.get(name)
        if old == new:
            continue
        if mine == new:  # the same, or taken out of both
            out[name] = 'have'
        elif mine is None:
            out[name] = 'new'
        else:
            out[name] = 'easy' if mine == old else 'look'
    return out


def group_of(found, differs):
    """The group a commit is listed in, from its pieces. A new helper beside a change to a piece we have goes with it."""
    kinds = set(found.values())
    if differs:
        return 'replies'
    for kind in ('look', 'easy', 'new', 'have'):
        if kind in kinds:
            return kind
    return 'other'


# --- The replies in their tests ----------------------------------------------------------------------------------------

class Unknown(Exception):
    pass


def value(node, names):
    """What a piece of a test stands for, when it is only text, lists of text and names for them. Nothing is called."""
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name) and node.id in names:
        return names[node.id]
    if isinstance(node, (ast.Tuple, ast.List)):
        return tuple(value(item, names) for item in node.elts)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = value(node.left, names), value(node.right, names)
        if type(left) is type(right) and isinstance(left, (str, tuple)):
            return left + right
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'items' and isinstance(node.func.value, ast.Dict):
        return tuple((value(k, names), value(v, names)) for k, v in zip(node.func.value.keys, node.func.value.values) if k is not None)
    raise Unknown


def bind(target, given, names):
    if isinstance(target, ast.Name):
        names[target.id] = given
    elif isinstance(target, ast.Tuple) and isinstance(given, tuple) and len(given) == len(target.elts):
        for part, one in zip(target.elts, given):
            bind(part, one, names)
    else:
        raise Unknown


def examples(source):
    """The replies a test file says how to read: {(reply, check, meanings)}, check 'is' or 'is not'."""
    found = set()
    checks = {'assertEqual': 'is', 'assertIn': 'is', 'assertNotEqual': 'is not', 'assertNotIn': 'is not'}

    def look(body, names):
        for node in body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                try:
                    bind(node.targets[0], value(node.value, names), names)
                except Unknown:  # made some other way: what the name stood for before no longer holds
                    for part in ast.walk(node.targets[0]):
                        if isinstance(part, ast.Name):
                            names.pop(part.id, None)
            elif isinstance(node, ast.For):
                try:
                    turns = value(node.iter, names)
                except Unknown:
                    continue
                for one in turns if isinstance(turns, tuple) else ():
                    try:
                        inner = dict(names)
                        bind(node.target, one, inner)
                    except Unknown:
                        continue
                    look(node.body, inner)
            elif isinstance(node, ast.With):
                look(node.body, names)
            elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Attribute):
                call = node.value
                if call.func.attr not in checks or len(call.args) < 2:
                    continue
                asked = call.args[0]
                if not (isinstance(asked, ast.Call) and ast.unparse(asked.func) == 'replies.classify' and len(asked.args) == 1 and not asked.keywords):
                    continue
                try:
                    text, kinds = value(asked.args[0], names), value(call.args[1], names)
                except Unknown:
                    continue
                kinds = kinds if isinstance(kinds, tuple) else (kinds,)
                if isinstance(text, str) and all(isinstance(k, str) for k in kinds):
                    found.add((text, checks[call.func.attr], kinds))

    try:
        tree = ast.parse(source or '')
    except (SyntaxError, ValueError):
        return found
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name.startswith('test'):
            look(node.body, {})
    return found


def read_differently(found):
    """The examples our reply reader gets another answer for: [(reply, check, their meanings, ours)]."""
    out = []
    for text, check, kinds in sorted(found):
        mine = replies.classify(text)
        fits = mine in kinds or mine in {SAME.get(k, k) for k in kinds} if check == 'is' else mine not in kinds
        if not fits:
            out.append((text, check, kinds, mine))
    return out


# --- What was decided --------------------------------------------------------------------------------------------------

def decided():
    return json.loads(DECIDED.read_text(encoding='utf-8'))


def decide(what, commits, why):
    known = decided()
    for commit in commits:
        full = git('rev-parse', '--verify', '--quiet', '--end-of-options', commit + '^{commit}').strip()
        known['decided'][full] = {'what': what, 'why': why, 'on': time.strftime('%Y-%m-%d'), 'change': plain(git('log', '-1', '--format=%s', full)).strip()}
        print(what + ': ' + full[:7] + ' ' + known['decided'][full]['change'])
    DECIDED.write_text(json.dumps(known, indent=1, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')


# --- Looking -----------------------------------------------------------------------------------------------------------

def fetch():
    git('fetch', '--quiet', '--no-tags', THEIRS, '+refs/heads/main:' + REF)


def commits(start):
    """Their changes since `start`, oldest first: {'id', 'parents', 'date', 'who', 'title', 'paths'}. What a contributor
    wrote is in commits of its own. The merge that accepted it is listed too when edits were made in the merge itself:
    git does the merge again and names the files where theirs came out another way."""
    out = []
    text = git('-c', 'core.quotePath=false', 'log', '--diff-merges=remerge', '--topo-order', '--reverse', '--no-renames', '--name-only', '--date=short',
               '--format=%x1e%H%x1f%P%x1f%ad%x1f%an%x1f%s%x1f', start + '..' + REF)
    for entry in text.split('\x1e')[1:]:
        ident, parents, date, who, title, paths = entry.split('\x1f')
        change = {'id': ident, 'parents': parents.split(), 'date': date, 'who': plain(who), 'title': plain(title), 'paths': [path for path in paths.split('\n') if path]}
        if change['paths'] or len(change['parents']) < 2:  # a merge that changed nothing itself only brings in commits listed already
            out.append(change)
    return out


def study(known, files):
    """Each of their changes since the start, with its group and what it touches."""
    found = commits(known['start'])
    now = {path: files.read(REF, path) for path in sorted({p for c in found for p in c['paths'] if p.startswith(TESTS) and p.endswith('.py')})}
    current = set().union(*(examples(text) for text in now.values() if text)) if now else set()
    seen = set()
    for change in found:
        change['pieces'], mine = {}, set()
        for path in change['paths']:
            if not path.endswith('.py'):
                continue
            after, befores = files.read(change['id'], path), [files.read(parent, path) for parent in change['parents']] or [None]
            if path.startswith(CODE):
                here = ROOT / (OURS + path[len(CODE):])
                ours = here.read_text(encoding='utf-8') if here.is_file() else None
                changed = [compare(before, after, ours) for before in befores]
                for name, kind in changed[0].items():
                    if all(name in one for one in changed):  # in a merge: a piece that is as neither side had it
                        change['pieces'][path[len(CODE):-3] + '.' + name] = kind
            elif path.startswith(TESTS) and 'classify(' in (after or ''):
                mine |= examples(after).difference(*(examples(before) for before in befores))
        mine = (mine & current) - seen  # one they changed again later counts for the change that has it as it is now
        seen |= mine
        change['differs'] = read_differently(mine)
        change['group'] = group_of(change['pieces'], change['differs'])
        change['decision'] = known['decided'].get(change['id'])
    return found


def short(text, most=170):
    text = ' '.join(plain(text).split())
    return text if len(text) <= most else text[:most].rstrip() + '...'


def line(change):
    return change['id'][:7] + ' ' + change['date'] + '  ' + change['title']


def write_report(found, where):
    new = [c for c in found if not c['decision']]
    later = [c for c in found if c['decision'] and c['decision']['what'] == 'later']
    words = {'easy': 'fits as it is', 'look': 'ours differs', 'new': 'not in ours', 'have': 'already the same'}
    out = ['# What the original project changed', '',
           str(len(found)) + ' changes since our copy split off. ' + str(len(new)) + ' not decided on yet, ' + str(len(later)) + ' put off for later.', '']
    for kind, title, about in GROUPS:
        here = [c for c in new if c['group'] == kind]
        if not here:
            continue
        out += ['## ' + title + ' (' + str(len(here)) + ')', '', about, '']
        for change in reversed(here):
            out.append('- `' + change['id'][:7] + '` ' + change['date'] + ' ' + change['title'].replace('`', "'") + ' (' + change['who'] + (', edited while merging' if len(change['parents']) > 1 else '') + ')')
            if kind in ('other', 'have'):
                continue
            for answer in words:
                named = [name for name, state in change['pieces'].items() if state == answer]
                if named:
                    out.append('  - ' + words[answer] + ': ' + ', '.join('`' + name + '`' for name in named[:12]) + (' and ' + str(len(named) - 12) + ' more' if len(named) > 12 else ''))
            for text, check, kinds, mine in change['differs'][:6]:
                out.append('  - "' + short(text).replace('`', "'") + '" theirs: ' + ('not ' if check == 'is not' else '') + ' or '.join(kinds) + ', ours: ' + mine)
            if len(change['differs']) > 6:
                out.append('  - and ' + str(len(change['differs']) - 6) + ' more replies: `py tools/check_upstream.py replies`')
        out.append('')
    if later:
        out += ['## Put off for later (' + str(len(later)) + ')', '']
        out += ['- `' + c['id'][:7] + '` ' + c['title'].replace('`', "'") + (': ' + c['decision']['why'] if c['decision']['why'] else '') for c in later] + ['']
    where.parent.mkdir(parents=True, exist_ok=True)
    where.write_text('\n'.join(out), encoding='utf-8', newline='\n')
    return new, later


def main(argv=None):
    parser = argparse.ArgumentParser(description='What the original project changed, and which of it is worth having here.')
    parser.add_argument('--offline', action='store_true', help='use what was fetched last time')
    sub = parser.add_subparsers(dest='command')
    sub.add_parser('replies')
    sub.add_parser('show').add_argument('commit')
    for name in ('take', 'skip', 'later'):
        one = sub.add_parser(name)
        one.add_argument('commits', nargs='+')
        one.add_argument('--why', default='')
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    if args.command in ('take', 'skip', 'later'):
        return decide(args.command, args.commits, args.why)
    if args.command == 'show':
        full = git('rev-parse', '--verify', '--quiet', '--end-of-options', args.commit + '^{commit}').strip()
        return print(''.join(c if c in '\n\t' or c.isprintable() else ' ' for c in git('show', '--no-color', '--no-ext-diff', '--no-textconv', full)))
    if not args.offline:
        fetch()
    files = Files()
    try:
        found = study(decided(), files)
    finally:
        files.close()
    if args.command == 'replies':
        for change in found:
            if change['differs'] and not (change['decision'] and change['decision']['what'] in ('take', 'skip')):
                print('\n' + line(change))
                for text, check, kinds, mine in change['differs']:
                    print('  theirs: ' + ('not ' if check == 'is not' else '') + ' or '.join(kinds) + '   ours: ' + mine + '\n    ' + ' '.join(plain(text).split()))
        return None
    new, later = write_report(found, REPORT)
    print(str(len(found)) + ' changes since our copy split off, ' + str(len(new)) + ' not decided on yet, ' + str(len(later)) + ' put off for later.')
    for kind, title, _ in GROUPS:
        count = sum(1 for c in new if c['group'] == kind)
        if count:
            print('  ' + str(count).rjust(4) + '  ' + title)
    print('In full: ' + str(REPORT))
    return None


if __name__ == '__main__':
    main()
