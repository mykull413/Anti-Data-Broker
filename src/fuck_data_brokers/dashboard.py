"""The dashboard: one page in your browser with where everything stands and a button for every command.

It is a small web server on this computer only (127.0.0.1), reachable by nothing else on the network. Every request
to it must carry a random key made when it starts, so a website you visit cannot press its buttons for you. The
buttons run the same commands as the command line, one at a time; the ones that need you to type (setup, fill, the
menu) open in a console window of their own."""

import http.server
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.parse
import webbrowser
from pathlib import Path

from . import clock, errors, extension, formcheck, formfill, laws, person, records, storage, tracker


PACKAGE_PARENT = Path(__file__).resolve().parent.parent  # the folder that holds the fuck_data_brokers package
PROJECT = PACKAGE_PARENT.parent if (PACKAGE_PARENT.parent / 'fuck_data_brokers.py').is_file() else Path.home()
TASK_NAME = 'Data broker removal (daily)'
RUN_TIMEOUT = 900  # seconds; a long send can take a while, at two seconds an email

# What the buttons may run, and what each one takes. Nothing else is ever run.
INT, TEXT, REF, FLAG = 'int', 'text', 'ref', 'flag'
COMMANDS = {
    'status': {}, 'extension': {}, 'inbox': {}, 'chase': {}, 'brokers': {}, 'more': {}, 'update': {},
    'letters': {'limit': INT, 'match': TEXT},
    'send': {'limit': INT},
    'auto': {'limit': INT, 'send': FLAG, 'inbox': FLAG},
    'forms': {'limit': INT},
    'sent': {'ref': REF}, 'noid': {'ref': REF}, 'checkform': {'ref': REF},
    'skip': {'text': TEXT, 'undo': FLAG},
    'business': {'switch': TEXT},
    'add': {'name': TEXT, 'email': TEXT, 'website': TEXT},
    'theirs': {'ref': REF, 'number': TEXT},
    'reply': {'ref': REF, 'text': TEXT},
}
WINDOWS = {'setup': ['setup'], 'fill': ['fill'], 'menu': []}  # these need you at the keyboard


def arguments(command, given):
    """The command line for one button, from what the page sent. Refuses anything not on the list."""
    if command not in COMMANDS:
        raise errors.Oops('Not a dashboard command: ' + str(command)[:40])
    takes, given = COMMANDS[command], dict(given or {})
    value = {}
    for key, kind in takes.items():
        raw = given.get(key)
        if raw in (None, '', False):
            continue
        if kind == INT:
            try:
                value[key] = str(max(1, min(500, int(raw))))
            except (TypeError, ValueError):
                raise errors.Oops(key + ' must be a number.') from None
        elif kind == FLAG:
            value[key] = bool(raw)
        elif kind == REF:
            ref = str(raw).strip().lower()
            if not ref.startswith('req-') or not all(c in '0123456789abcdef' for c in ref[4:]) or len(ref) != 12:
                raise errors.Oops('That is not a request reference (req-1a2b3c4d).')
            value[key] = ref
        else:
            value[key] = ' '.join(str(raw).split()) if key != 'text' or command != 'reply' else str(raw)
            if len(value[key]) > (200000 if command == 'reply' else 300):
                raise errors.Oops(key + ' is too long.')
    if command == 'theirs':
        if 'ref' not in value or not value.get('number'):
            raise errors.Oops('Give the reference and their number.')
        return ['list', '--theirs', value['ref'], value['number']]
    if command == 'business':
        if value.get('switch') not in ('on', 'off'):
            raise errors.Oops('Work-contact sellers: on or off.')
        return ['business', value['switch']]
    if command == 'add':
        if not value.get('name') or not value.get('email'):
            raise errors.Oops('A broker needs a name and an email address.')
        return ['add', value['name'], value['email']] + ([value['website']] if value.get('website') else [])
    if command in ('sent', 'noid', 'checkform') and 'ref' not in value:
        raise errors.Oops('Pick a request first.')
    if command == 'skip' and not value.get('text'):
        raise errors.Oops('Type part of the broker names to skip.')
    line = [command]
    for key, kind in takes.items():
        if key not in value or command == 'reply':
            continue
        if kind == FLAG:
            line.append('--' + key)
        elif kind == INT or (command == 'letters' and key == 'match'):
            line += ['--' + key, value[key]]
        else:
            line.append(value[key])
    return line


def tool_command(line):
    """How to start the tool itself with these words: the same Python, the same copy of the code."""
    return [sys.executable, '-m', 'fuck_data_brokers'] + list(line)


def child_env():
    env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUTF8='1')
    env['PYTHONPATH'] = str(PACKAGE_PARENT) + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
    return env


running = threading.Lock()


def run(command, given, runner=subprocess.run):
    """Run one button's command and return what it printed. One at a time: the tool keeps a lock of its own as well."""
    line = arguments(command, given)
    given = dict(given or {})
    if command == 'send' or command == 'auto' and given.get('send'):
        if not os.environ.get('FDB_SMTP_PASS'):
            raise errors.Oops('No app password in this dashboard, so it cannot send. Start the dashboard with its shortcut '
                              '(windows\\dashboard.ps1), which reads your saved password, or let the daily run send.')
    if command == 'inbox' or command == 'auto' and given.get('inbox'):
        if not os.environ.get('FDB_SMTP_PASS'):
            raise errors.Oops('No app password in this dashboard, so it cannot read your mailbox. Start it with its shortcut.')
    reply_file = None
    if command == 'reply':
        text = str((given or {}).get('text') or '')
        if not text.strip():
            raise errors.Oops('Paste the broker\'s reply first.')
        handle, reply_file = tempfile.mkstemp(prefix='reply-', suffix='.txt', dir=str(storage.home()))
        with os.fdopen(handle, 'w', encoding='utf-8') as out:
            out.write(text)
        line = ['reply'] + ([arguments('sent', {'ref': given['ref']})[1]] if given.get('ref') else []) + [reply_file]  # a bad reference is refused here
    if not running.acquire(timeout=1):
        raise errors.Oops('Another button is still at work. Wait for it to finish.')
    try:
        done = runner(tool_command(line), cwd=str(PROJECT), env=child_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                      stderr=subprocess.STDOUT, timeout=RUN_TIMEOUT, encoding='utf-8', errors='replace')
        return {'command': ' '.join(line[:1] + [w for w in line[1:] if w != reply_file]), 'code': done.returncode, 'output': (done.stdout or '').strip() or '(nothing printed)'}
    except subprocess.TimeoutExpired:
        return {'command': line[0], 'code': 1, 'output': 'It took longer than ' + str(RUN_TIMEOUT // 60) + ' minutes and was stopped. Whatever it finished is recorded.'}
    finally:
        running.release()
        if reply_file:
            try:
                os.remove(reply_file)
            except OSError:
                pass


def open_window(name):
    """Start an interactive command in a console window of its own, in the project folder."""
    if name not in WINDOWS:
        raise errors.Oops('Not a dashboard window: ' + str(name)[:40])
    words = ' '.join(WINDOWS[name])
    if os.name != 'nt':
        return {'command': name, 'code': 0, 'output': 'Run this in a terminal: fuck-data-brokers ' + words}
    script = ('$env:PYTHONPATH = ' + ps_quote(str(PACKAGE_PARENT)) + '; Set-Location -LiteralPath ' + ps_quote(str(PROJECT)) + '; & '
              + ps_quote(sys.executable) + ' -m fuck_data_brokers ' + words)
    subprocess.Popen(['powershell.exe', '-NoExit', '-NoProfile', '-Command', script], cwd=str(PROJECT), creationflags=subprocess.CREATE_NEW_CONSOLE)
    return {'command': name, 'code': 0, 'output': 'Opened in a new window: ' + (words or 'the menu') + '. Come back here and press Refresh when you are done.'}


def ps_quote(text):
    return "'" + str(text).replace("'", "''") + "'"


def open_page(name):
    if name not in ('send.html', 'forms.html'):
        raise errors.Oops('Not a page of the tool: ' + str(name)[:40])
    page = storage.home() / 'outbox' / name
    if not page.exists():
        raise errors.Oops('That page has not been written yet. Write letters first.')
    webbrowser.open(page.resolve().as_uri())
    return {'command': 'open ' + name, 'code': 0, 'output': 'Opened ' + name + ' in your browser.'}


def next_run():
    """When Task Scheduler runs the daily task next, or why it will not."""
    if os.name != 'nt' or not shutil.which('schtasks'):
        return ''
    try:
        found = subprocess.run(['schtasks', '/Query', '/TN', TASK_NAME, '/FO', 'LIST'], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ''
    if found.returncode != 0:
        return 'No daily task. Run windows\\setup.ps1 to create one.'
    lines = dict(line.split(':', 1) for line in found.stdout.splitlines() if ':' in line)
    status = lines.get('Status', '').strip()
    return (lines.get('Next Run Time', '').strip() + (' (' + status + ')' if status and status != 'Ready' else '')).strip()


def latest_log(lines=60):
    folder = storage.home() / 'logs'
    logs = sorted(folder.glob('auto-*.log')) if folder.is_dir() else []
    if not logs:
        return {'name': '', 'text': ''}
    raw = logs[-1].read_bytes()
    text = raw.decode('utf-16', 'replace') if raw[:2] in (b'\xff\xfe', b'\xfe\xff') else raw.decode('utf-8-sig', 'replace')
    return {'name': logs[-1].name, 'text': '\n'.join(text.replace('\x00', '').splitlines()[-lines:])}


def copy_values(profile):
    """What the copy buttons beside a form give you, in the order forms ask for it."""
    if not profile:
        return []
    values, middle = formfill.bookmark_values(profile)
    pairs = [('Full name', values['name']), ('First', values['first']), ('Middle', middle), ('Last', values['last'])]
    pairs += [('Email' if n == 0 else 'Email ' + str(n + 1), e) for n, e in enumerate(person.lookup_emails(profile))]
    pairs += [('City', values['city']), ('State', values['region']), ('Country', values['country'])]
    return [[label, value] for label, value in pairs if value]


def snapshot():
    """Everything the page shows, read from the saved state. Reading only: nothing is changed."""
    state = storage.load()
    profile = state.get('profile') or {}
    now = clock.now()
    queued = {}
    for item in state.get('mail', []):
        queued.setdefault(item['ref'], []).append(item['label'])
    rows = []
    for request in state['requests'].values():
        broker = state['brokers'].get(request['broker']) or {}
        waiting_form = records.form_waiting(request)
        rows.append({'ref': request['ref'], 'company': broker.get('name', request['broker']), 'state': request['state'],
                     'words': tracker.STATE_WORDS.get(request['state'], request['state']),
                     'sent': clock.day(request['sent_at']) if request.get('sent_at') else '', 'due': clock.day(request['due_at']) if request.get('due_at') else '',
                     'overdue': bool(request['state'] in ('sent', 'acknowledged', 'answered') and request.get('due_at') and request['due_at'] < now),
                     'theirs': request.get('their_ref', ''), 'to': broker.get('email', ''), 'queued': queued.get(request['ref'], []),
                     'form': formcheck.request_form(state, request) if waiting_form else '', 'form_waiting': waiting_form,
                     'last': (request.get('log') or [''])[-1], 'log': request.get('log', [])})
    rows.sort(key=lambda r: (r['company'].lower(), r['ref']))
    counts = {}
    for row in rows:
        key = 'form' if row['form_waiting'] else row['state']
        counts[key] = counts.get(key, 0) + 1
    return {
        'profile': {'name': profile.get('name', ''), 'sender': profile.get('email', ''), 'lookup': person.lookup_emails(profile) if profile else [],
                    'location': ', '.join(profile[k] for k in ('city', 'region', 'country') if profile.get(k)),
                    'law': laws.LAW_NAME.get(profile.get('place'), '') if profile.get('place') else '', 'reply_only': bool(profile.get('reply_only'))},
        'brokers': {'known': len(state['brokers']), 'with_email': sum(1 for b in state['brokers'].values() if b.get('email')), 'business': bool(state.get('business'))},
        'counts': counts, 'overdue': sum(1 for r in rows if r['overdue']), 'to_send': len(records.unsent(state)), 'requests': rows,
        'queue': [{k: e[k] for k in ('ref', 'company', 'url', 'body', 'own_browser')} for e in formfill.own_browser_queue(state)] if profile else [],
        'bookmark': formfill.bookmarklet(state) if profile else '',
        'extension': {'ready': extension.folder().is_dir(), 'folder': str(extension.folder())},
        'copy': copy_values(profile),
        'password': bool(os.environ.get('FDB_SMTP_PASS')), 'next_run': next_run(), 'log': latest_log(), 'today': clock.day(now),
    }


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = 'fdb-dashboard'
    key = ''
    origin = ''

    def log_message(self, *args):  # quiet: the console shows only the address
        pass

    def allowed(self, given):
        """This computer, this server's own address (not a name some website pointed at 127.0.0.1), and the key."""
        host_ok = self.headers.get('Host', '') == self.origin.split('//', 1)[1]
        came_from = self.headers.get('Origin')
        return host_ok and (came_from is None or came_from == self.origin) and secrets.compare_digest(str(given or ''), self.key)

    def answer(self, code, body, kind='application/json'):
        data = body.encode('utf-8') if isinstance(body, str) else json.dumps(body).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', kind + '; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(url.query)
        if not self.allowed((query.get('t') or [''])[0] if url.path == '/' else self.headers.get('X-Key')):
            return self.answer(403, {'error': 'Open the dashboard from its own window or shortcut.'})
        if url.path == '/':
            return self.answer(200, PAGE, 'text/html')
        if url.path == '/api/state':
            try:
                return self.answer(200, snapshot())
            except errors.Oops as problem:
                return self.answer(200, {'error': str(problem)})
        return self.answer(404, {'error': 'Not here.'})

    def do_POST(self):
        if not self.allowed(self.headers.get('X-Key')) or self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
            return self.answer(403, {'error': 'Not allowed.'})
        try:
            length = int(self.headers.get('Content-Length') or 0)
            asked = json.loads(self.rfile.read(min(length, 400000)) or b'{}')
            what, given = str(asked.get('do', '')), asked.get('args') or {}
            if what == 'window':
                return self.answer(200, open_window(str(given.get('name', ''))))
            if what == 'page':
                return self.answer(200, open_page(str(given.get('name', ''))))
            return self.answer(200, run(what, given))
        except errors.Oops as problem:
            return self.answer(200, {'command': '', 'code': 1, 'output': str(problem)})
        except (ValueError, TypeError):
            return self.answer(400, {'command': '', 'code': 1, 'output': 'That request could not be read.'})


def serve(port=0, open_browser=True):
    person.need_profile(storage.load())
    server = http.server.ThreadingHTTPServer(('127.0.0.1', int(port)), Handler)
    Handler.key = secrets.token_urlsafe(24)
    Handler.origin = 'http://127.0.0.1:' + str(server.server_address[1])
    address = Handler.origin + '/?t=' + Handler.key
    print('The dashboard is running on this computer only.\n' + ('It can send and read mail with your saved app password.\n' if os.environ.get('FDB_SMTP_PASS') else
          'No app password here: sending and reading mail are off. Start it with windows\\dashboard.ps1 for those.\n')
          + 'Open: ' + address + '\nClose this window, or press Ctrl+C, to stop it.')
    if open_browser:
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


PAGE = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Data broker dashboard</title>
<style>
:root{--bg:#f6f7f9;--card:#fff;--ink:#16181d;--muted:#5d6472;--line:#e2e5ea;--accent:#1f5fd6;--good:#147a3d;--warn:#a15c00;--bad:#b42318;--chip:#eef1f5}
@media (prefers-color-scheme:dark){:root{--bg:#121417;--card:#1b1e23;--ink:#e8eaee;--muted:#9aa3b2;--line:#2c3139;--accent:#6ea0ff;--good:#4cc27a;--warn:#f0a23a;--bad:#ff6b5e;--chip:#252a31}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 system-ui,-apple-system,Segoe UI,sans-serif}
header{padding:20px 28px 8px;display:flex;flex-wrap:wrap;gap:8px 28px;align-items:baseline}
h1{font-size:22px;margin:0}h2{font-size:15px;margin:0 0 10px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted)}
.who{color:var(--muted)}.who b{color:var(--ink)}
main{padding:8px 28px 40px;display:grid;gap:18px;grid-template-columns:minmax(0,1fr) 360px}
@media (max-width:1100px){main{grid-template-columns:1fr}}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:10px}
.tile{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px;cursor:pointer}
.tile .n{font-size:26px;font-weight:650;font-variant-numeric:tabular-nums}.tile .l{color:var(--muted);font-size:13px}
.tile.on{outline:2px solid var(--accent)}
.good .n{color:var(--good)}.warn .n{color:var(--warn)}.bad .n{color:var(--bad)}
button,.btn{font:inherit;border:1px solid var(--line);background:var(--chip);color:var(--ink);border-radius:7px;padding:6px 11px;cursor:pointer}
button:hover{border-color:var(--accent)}button.primary{background:var(--accent);border-color:var(--accent);color:#fff}
button:disabled{opacity:.5;cursor:wait}
.group{margin-bottom:16px}.group:last-child{margin-bottom:0}.row{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:6px 0}
input,select,textarea{font:inherit;color:var(--ink);background:var(--bg);border:1px solid var(--line);border-radius:7px;padding:6px 8px}
input.num{width:64px}textarea{width:100%;min-height:90px;resize:vertical}
table{width:100%;border-collapse:collapse;font-size:14px}th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:600;font-size:12px;text-transform:uppercase;letter-spacing:.03em}
tr.req{cursor:pointer}tr.req:hover{background:var(--chip)}td.ref{font-family:ui-monospace,Consolas,monospace;font-size:12px;color:var(--muted)}
.pill{display:inline-block;padding:1px 8px;border-radius:99px;background:var(--chip);font-size:12px;white-space:nowrap}
.pill.done,.pill.no_record{color:var(--good)}.pill.form,.pill.id_wall,.pill.draft{color:var(--warn)}.pill.refused,.pill.bounced,.pill.late{color:var(--bad)}
.detail td{background:var(--chip)}.detail pre{white-space:pre-wrap;overflow-wrap:anywhere;margin:6px 0;font-size:13px}.detail a{overflow-wrap:anywhere}
pre.out{white-space:pre-wrap;overflow-wrap:anywhere;background:var(--bg);border:1px solid var(--line);border-radius:7px;padding:10px;max-height:360px;overflow:auto;font-size:13px;margin:0}
.muted{color:var(--muted)}.small{font-size:13px}.bar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px}
.err{color:var(--bad)}a{color:var(--accent)}
a.btn{text-decoration:none;display:inline-block}a.bm{background:var(--accent);border-color:var(--accent);color:#fff;cursor:grab}
.fname{font-size:18px;font-weight:650}.badge{display:inline-block;margin-left:8px;padding:1px 8px;border-radius:99px;font-size:12px;background:var(--chip);color:var(--warn)}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0}.chips button{font-size:13px;padding:4px 9px}
</style></head><body>
<header><h1>Data broker dashboard</h1><div class="who" id="who">Loading...</div></header>
<main>
<section style="display:grid;gap:18px;align-content:start">
  <div class="card"><h2>Daily run log <span class="muted" id="logname"></span></h2><pre class="out" id="log"></pre></div>
  <div class="tiles" id="tiles"></div>
  <div class="card">
    <div class="bar"><h2 style="margin:0;flex:1">Forms to do <span class="muted" id="fcount"></span></h2>
      <button onclick="go('extension')">Set up the browser button</button></div>
    <div class="muted small" id="exthelp"></div>
    <div class="muted small" style="margin-top:4px">No extension? Drag this to your bookmarks bar instead, and again when new forms appear: <a class="btn bm" id="bm" href="#" title="Drag this to your bookmarks bar">&#9998; Fill this form</a></div>
    <div id="fcur" style="margin-top:12px"></div>
  </div>
  <div class="card">
    <div class="bar"><h2 style="margin:0;flex:1">Requests</h2>
      <input id="q" placeholder="Search company or reference" style="min-width:220px">
      <select id="f"><option value="">All</option></select>
      <button onclick="load()">Refresh</button></div>
    <table><thead><tr><th>Company</th><th>Where it stands</th><th>Sent</th><th>Due</th><th>Their no.</th><th>Ref</th></tr></thead><tbody id="rows"></tbody></table>
    <div class="muted small" id="shown"></div>
  </div></section>
<aside style="display:grid;gap:18px;align-content:start">
  <div class="card"><h2>Output</h2><pre class="out" id="out">Press a button. What it prints shows up here.</pre></div>
  <div class="card">
    <div class="group"><h2>Every day</h2>
      <div class="muted small" id="sched"></div>
      <div class="row"><button class="primary" onclick="go('auto',{limit:v('al'),send:true,inbox:true},'Write, send and read mail now: the same as the daily run?')">Run the daily routine now</button> new letters <input class="num" id="al" value="40"></div>
      <div class="row"><button onclick="go('inbox')">Check inbox for replies</button><button onclick="go('chase')">Chase late brokers</button></div>
      <div class="row"><button onclick="go('letters',{limit:v('ll')})">Write letters</button><input class="num" id="ll" value="20"><button onclick="go('send',{limit:v('sl')},'Send the letters waiting to go?')">Send waiting letters</button><input class="num" id="sl" value="40"></div>
      <div class="row"><button onclick="go('brokers')">Refresh the broker list</button><button onclick="go('status')">Status</button></div>
    </div>
    <div class="group"><h2>Forms</h2>
      <div class="row"><button class="primary" onclick="win('fill')">Fill in forms</button><button onclick="page('forms.html')">Open forms page</button><button onclick="page('send.html')">Open send page</button></div>
      <div class="row"><button onclick="go('forms',{limit:v('fl')})">Add form-only brokers</button><input class="num" id="fl" value="10"></div>
    </div>
    <div class="group"><h2>A broker answered</h2>
      <textarea id="reply" placeholder="Paste the broker's email here: subject and text"></textarea>
      <div class="row"><input id="replyref" placeholder="req-... (if not in the text)" style="width:190px"><button onclick="go('reply',{ref:v('replyref'),text:v('reply')}).then(r=>{if(r&&!r.code)document.getElementById('reply').value=''})">Read the reply</button></div>
    </div>
    <div class="group"><h2>Selected request</h2>
      <div class="muted small" id="sel">Click a request in the table.</div>
      <div class="row"><button onclick="sel1('sent','Record this one as sent or submitted?')">Mark sent / submitted</button><button onclick="sel1('noid','Their form demands ID: carry on in writing instead?')">Form demands ID</button><button onclick="sel1('checkform')">Check their form</button></div>
      <div class="row"><input id="theirs" placeholder="Their own case number" style="width:190px"><button onclick="selTheirs()">Note their number</button></div>
    </div>
    <div class="group"><h2>Brokers</h2>
      <div class="row"><input id="skipt" placeholder="Part of a name" style="width:170px"><button onclick="go('skip',{text:v('skipt')},'Never write to brokers whose name contains this?')">Skip</button><button onclick="go('skip',{text:v('skipt'),undo:true})">Un-skip</button></div>
      <div class="row"><input id="an" placeholder="Name" style="width:120px"><input id="ae" placeholder="privacy@..." style="width:150px"></div>
      <div class="row"><input id="aw" placeholder="Website (optional)" style="width:200px"><button onclick="go('add',{name:v('an'),email:v('ae'),website:v('aw')})">Add broker</button></div>
      <div class="row">Work-contact sellers: <button onclick="go('business',{switch:'on'})">Write to them</button><button onclick="go('business',{switch:'off'})">Leave them out</button></div>
    </div>
    <div class="group"><h2>You and the tool</h2>
      <div class="row"><button onclick="win('setup')">Edit my details</button><button onclick="win('menu')">Classic menu</button></div>
      <div class="row"><button onclick="go('more')">Free official steps</button><button onclick="go('update')">Check for updates</button></div>
    </div>
  </div>
</aside>
</main>
<script>
const KEY=new URLSearchParams(location.search).get('t');history.replaceState(null,'','/');
let data=null,filter='',selected=null,open=null;
const TILES=[['sent','Sent, waiting',''],['draft','Letters to send','warn'],['form','Forms to fill','warn'],['acknowledged','"Received"',''],['answered','Answered excuse',''],['answer_waiting','Answer to send','warn'],['done','They say deleted','good'],['no_record','Hold nothing','good'],['refused','Refused twice','bad'],['bounced','Dead address','bad'],['id_wall','Form wants ID','bad']];
const $=id=>document.getElementById(id),v=id=>$(id).value.trim();
const el=(tag,props,...kids)=>{const e=document.createElement(tag);Object.assign(e,props||{});for(const k of kids)e.append(k);return e};
async function api(path,body){const r=await fetch(path,{method:body?'POST':'GET',headers:Object.assign({'X-Key':KEY},body?{'Content-Type':'application/json'}:{}),body:body?JSON.stringify(body):undefined});return r.json()}
async function load(){
  try{data=await api('/api/state')}catch(e){$('who').textContent='The dashboard has stopped. Start it again from its shortcut.';return}
  if(data.error){$('who').textContent=data.error;return}
  const p=data.profile;$('who').innerHTML='';
  $('who').append(el('b',{textContent:p.name}),' · sends from '+p.sender+' · brokers find you by '+p.lookup.join(', ')+(p.location?' · '+p.location:'')+(p.law?' · '+p.law:''),
    el('span',{className:data.password?'':'err',textContent:data.password?' · mail on':' · no app password: sending and inbox off'}));
  $('sched').textContent=(data.next_run?'Next daily run: '+data.next_run+'. ':'')+data.to_send+' email(s) waiting to go. '+data.brokers.known+' brokers known, '+data.brokers.with_email+' by email.';
  const t=$('tiles');t.innerHTML='';
  const tile=(key,label,cls,n)=>{const d=el('div',{className:'tile '+cls+(filter===key?' on':'')},el('div',{className:'n',textContent:n}),el('div',{className:'l',textContent:label}));d.onclick=()=>{filter=filter===key?'':key;$('f').value=filter;load()};t.append(d)};
  tile('','All requests','',data.requests.length);
  for(const [k,l,c] of TILES){if(data.counts[k]||['sent','draft','form','done'].includes(k))tile(k,l,c,data.counts[k]||0)}
  tile('late','Overdue',data.overdue?'bad':'',data.overdue);
  const f=$('f');if(f.options.length<2){for(const [k,l] of TILES.concat([['late','Overdue']]))f.append(el('option',{value:k,textContent:l}))}
  f.value=filter;rows();queue();
  $('logname').textContent=data.log.name;$('log').textContent=data.log.text||'No daily run yet.';
}
function rows(){
  const q=v('q').toLowerCase(),body=$('rows');body.innerHTML='';let n=0;
  for(const r of data.requests){
    const key=r.form_waiting?'form':r.state;
    if(filter==='late'?!r.overdue:filter&&key!==filter)continue;
    if(q&&!(r.company.toLowerCase().includes(q)||r.ref.includes(q)))continue;
    n++;
    const tr=el('tr',{className:'req'},el('td',{textContent:r.company}),el('td',{},el('span',{className:'pill '+(r.overdue?'late':key),textContent:r.overdue?'overdue':(r.form_waiting?'form to fill in':r.words)})),
      el('td',{textContent:r.sent||'—'}),el('td',{textContent:r.due||'—'}),el('td',{textContent:r.theirs||''}),el('td',{className:'ref',textContent:r.ref}));
    tr.onclick=()=>{selected=r;open=open===r.ref?null:r.ref;$('sel').textContent=r.company+' · '+r.ref+' · '+(r.form_waiting?'form to fill in':r.words);rows()};
    body.append(tr);
    if(open===r.ref){const td=el('td',{colSpan:6});
      td.append(el('div',{className:'small',textContent:(r.to?'Email: '+r.to:'No email on record')+(r.queued.length?' · waiting to go: '+r.queued.join(', '):'')}));
      if(r.form){td.append(el('div',{className:'small'},'Form: ',el('a',{href:r.form,target:'_blank',rel:'noopener noreferrer',textContent:r.form})))}
      td.append(el('pre',{textContent:r.log.join('\n')}));body.append(el('tr',{className:'detail'},td))}
  }
  $('shown').textContent=n+' of '+data.requests.length+' shown';
}
const skipped=new Set();
function queue(){
  $('bm').href=data.bookmark||'#';
  $('exthelp').textContent=data.extension.ready?'Browser button: its folder is '+data.extension.folder+'. Not in your browser yet? chrome://extensions, Developer mode, Load unpacked, that folder. It keeps itself up to date.':'Once: press Set up the browser button, then follow the steps it shows (about a minute).';
  const todo=data.queue.filter(e=>!skipped.has(e.ref)),box=$('fcur');box.innerHTML='';
  $('fcount').textContent=data.queue.length?'('+data.queue.length+')':'';
  if(!todo.length){box.append(el('div',{className:'muted',textContent:data.queue.length?'You skipped the rest for now. Reload the page to see them again.':'No forms waiting.'}));return}
  const e=todo[0];
  box.append(el('div',{},el('span',{className:'fname',textContent:e.company}),el('span',{className:'muted small',textContent:'  '+e.ref}),
    e.own_browser?el('span',{className:'badge',textContent:e.own_browser+' check: only your own browser gets through'}):''));
  const row=el('div',{className:'row'});
  const opener=el('a',{className:'btn primary',href:/^https:\/\//i.test(e.url)?e.url:'#',target:'_blank',rel:'noopener noreferrer',textContent:/^https:\/\//i.test(e.url)?'1. Open their form':'No form link on record'});
  opener.style.cssText='background:var(--accent);border-color:var(--accent);color:#fff';
  const done=el('button',{textContent:'3. Submitted'});done.onclick=()=>go('sent',{ref:e.ref});
  const id=el('button',{textContent:'Wants ID'});id.onclick=()=>go('noid',{ref:e.ref},e.company+': their form demands ID. Carry on in writing instead?');
  const skip=el('button',{textContent:'Skip for now'});skip.onclick=()=>{skipped.add(e.ref);queue()};
  row.append(opener,el('span',{className:'muted small',textContent:'2. click the browser button, do the check, submit'}),done,id,skip);box.append(row);
  const chips=el('div',{className:'chips'});
  for(const [label,value] of data.copy.concat([['Request text',e.body]])){const b=el('button',{textContent:'Copy '+label.toLowerCase(),title:value});
    b.onclick=async()=>{try{await navigator.clipboard.writeText(value);b.textContent='Copied';setTimeout(()=>b.textContent='Copy '+label.toLowerCase(),1200)}catch(x){$('out').textContent=value}};chips.append(b)}
  box.append(chips);
  if(todo.length>1)box.append(el('div',{className:'muted small',textContent:'Next: '+todo.slice(1,6).map(n=>n.company).join(', ')+(todo.length>6?' and '+(todo.length-6)+' more':'')}));
}
async function go(command,args,ask){
  if(ask&&!confirm(ask))return;
  const buttons=[...document.querySelectorAll('button')];buttons.forEach(b=>b.disabled=true);$('out').textContent='Running '+command+'...';
  try{const r=await api('/api/run',{do:command,args:args||{}});$('out').textContent=(r.command?'> '+r.command+'\n\n':'')+r.output;$('out').className='out'+(r.code?' err':'');await load();return r}
  catch(e){$('out').textContent='The dashboard did not answer. Is its window still open?'}
  finally{buttons.forEach(b=>b.disabled=false)}
}
async function win(name){const r=await api('/api/run',{do:'window',args:{name}});$('out').textContent=r.output}
async function page(name){const r=await api('/api/run',{do:'page',args:{name}});$('out').textContent=r.output}
function sel1(command,ask){if(!selected){$('out').textContent='Click a request in the table first.';return}go(command,{ref:selected.ref},ask&&selected.company+': '+ask)}
function selTheirs(){if(!selected){$('out').textContent='Click a request in the table first.';return}go('theirs',{ref:selected.ref,number:v('theirs')})}
$('bm').onclick=e=>{e.preventDefault();$('out').textContent='Drag the Fill this form button to your bookmarks bar, then click it there when a broker form is open.'};
$('q').oninput=()=>data&&rows();$('f').onchange=e=>{filter=e.target.value;load()};
load();setInterval(load,60000);
</script></body></html>'''
