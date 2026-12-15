"""Personas: the files are plain data and checked, a site's refusal is final, and the browser is only ever told to
open a page and scroll."""

import contextlib
import http.client
import io
import json
import os
import random
import socket
import sys
from pathlib import Path
from unittest import mock

from anti_data_broker import browser, cli, errors, persona, storage

from .support import FdbCase


GOOD = {'name': 'Lawn Bowls Fanatic', 'about': 'Rolls on Sundays.', 'sites': ['https://www.example.com/', 'https://www.example.org/clubs/', 'https://news.example.net/bowls/']}


class FakeBrowser:
    opened = []

    def __init__(self, show=False):
        self.show = show

    def __enter__(self):
        return self

    def __exit__(self, *problem):
        return False

    def visit(self, url, seconds, scrolls=()):
        FakeBrowser.opened.append((url, seconds))
        return 'broken' not in url


class PersonaTests(FdbCase):
    def test_five_personas_come_with_the_tool_and_every_one_passes_the_check(self):
        files = sorted(persona.SHIPPED.glob('*.json'))
        self.assertEqual(len(files), 5)
        for file in files:
            who = persona.read(file)
            self.assertEqual(persona.slug(who['name']), file.stem, 'a shipped file is named after its persona')
            self.assertRegex(who.get('checked', ''), r'^\d{4}-\d\d-\d\d$')
        self.assertEqual(len(persona.everyone()), 5)

    def test_a_persona_file_is_plain_data_and_anything_else_is_refused(self):
        self.assertEqual(persona.check(GOOD)['sites'][1], 'https://www.example.org/clubs/')
        bad_sites = ['http://www.example.com/', 'https://www.example.com/?ref=me', 'https://www.example.com/#x', 'https://someone:pw@www.example.com/', 'https://www.example.com:8443/',
                     'https://localhost/', 'https://router.local/', 'https://10.' + '0.0.1/', 'https://[::1]/', 'file:///etc/passwd', 'javascript:alert(1)', 'https://www.example.com/a b', 7]
        for site in bad_sites:
            with self.assertRaises(errors.Oops, msg=str(site)):
                persona.check(dict(GOOD, sites=GOOD['sites'] + [site]))
        for change in ({'name': 'x'}, {'name': '<script>'}, {'about': 'see https://www.example.com'}, {'sites': GOOD['sites'][:2]}, {'sites': GOOD['sites'][:1] * 3}, {'sites': 'https://www.example.com/'},
                       {'run': 'rm -rf'}, {'searches': ['tractors']}, {'checked': 'yesterday'}):
            with self.assertRaises(errors.Oops, msg=str(change)):
                persona.check(dict(GOOD, **change))
        with self.assertRaises(errors.Oops):
            persona.check([GOOD])

    def test_your_own_persona_is_added_listed_worn_by_name_and_removed(self):
        file = Path(self.folder.name, 'mine.json')
        file.write_text(json.dumps(GOOD), encoding='utf-8')
        self.assertEqual(persona.add(file)['key'], 'lawn-bowls-fanatic')
        self.assertTrue(persona.get('lawn bowls')['yours'])
        self.assertEqual(len(persona.everyone()), 6)
        file.write_text(json.dumps(dict(GOOD, name='Weekend Angler')), encoding='utf-8')
        with self.assertRaises(errors.Oops):
            persona.add(file)
        file.write_text('{not json', encoding='utf-8')
        with self.assertRaises(errors.Oops):
            persona.add(file)
        with self.assertRaises(errors.Oops):
            persona.remove('weekend-angler')
        persona.remove('lawn-bowls-fanatic')
        with self.assertRaises(errors.Oops):
            persona.get('lawn')

    def test_a_site_that_refuses_automated_visits_is_left_alone(self):
        answers = {'https://www.example.com': (200, 'User-agent: *\nDisallow: /private/\n'), 'https://www.example.org': (403, ''), 'https://news.example.net': (404, ''), 'https://slow.example.com': (503, '')}
        asked = []

        def fetch(site):
            asked.append(site)
            if site not in answers:
                raise OSError('unreachable')
            return answers[site]
        rules = {}
        self.assertTrue(persona.allowed('https://www.example.com/fishing/', rules, fetch))
        self.assertFalse(persona.allowed('https://www.example.com/private/x', rules, fetch))
        self.assertFalse(persona.allowed('https://www.example.org/', rules, fetch), 'a robots file that is refused refuses everything')
        self.assertTrue(persona.allowed('https://news.example.net/', rules, fetch), 'no robots file refuses nothing')
        self.assertFalse(persona.allowed('https://slow.example.com/', rules, fetch))
        self.assertFalse(persona.allowed('https://gone.example.com/', rules, fetch))
        self.assertEqual(len(asked), 5, 'each site is asked once a session')

    def test_robots_bom_and_http_client_errors_still_fail_closed(self):
        # A UTF-8 BOM on line 1 must not hide the User-agent directive from RobotFileParser.
        rules = {}
        bom_robots = lambda site: (200, '\ufeffUser-agent: *\nDisallow: /private/\n')
        self.assertTrue(persona.allowed('https://bom.example.com/public/', rules, bom_robots))
        self.assertFalse(persona.allowed('https://bom.example.com/private/x', rules, bom_robots))

        # fetch_robots itself strips a leading UTF-8 BOM when decoding the HTTP body.
        class BomResponse(io.BytesIO):
            status = 200
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        reader = mock.Mock(open=mock.Mock(return_value=BomResponse(b'\xef\xbb\xbfUser-agent: *\nDisallow: /\n')))
        with mock.patch.object(persona.urllib.request, 'build_opener', return_value=reader):
            status, text = persona.fetch_robots('https://bom-wire.example.com')
        self.assertEqual(status, 200)
        self.assertTrue(text.startswith('User-agent: *'))

        # Broken HTTP responses raise http.client.HTTPException (not OSError/ValueError) and must leave the page alone.
        for error in (http.client.IncompleteRead(b'part'), http.client.BadStatusLine('garbage')):
            def broken(site, err=error):
                raise err
            self.assertFalse(persona.allowed('https://broken-http.example.com/', {}, broken))

    def test_robots_are_read_only_from_public_websites(self):
        # A redirect is followed only to an address a persona could name itself.
        asked, follow = persona.urllib.request.Request('https://www.example.com/robots.txt'), persona.StayPublic()
        for there in ('http://127.0.0.1:8080/latest/meta-data/', 'https://169.254.169.254/latest/', 'https://localhost/robots.txt',
                      'https://metadata.google.internal/', 'http://www.example.org/robots.txt'):
            self.assertIsNone(follow.redirect_request(asked, None, 302, 'Found', {}, there), there)
        self.assertEqual(follow.redirect_request(asked, None, 301, 'Moved', {}, 'https://www.example.org/robots.txt').full_url, 'https://www.example.org/robots.txt')

        # A public-looking name that points to this computer is never connected to, and its site is left alone.
        listener = socket.create_server(('127.0.0.1', 0))
        listener.setblocking(False)
        here = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', listener.getsockname()[1]))]
        with listener, mock.patch.object(persona.socket, 'getaddrinfo', return_value=here):
            with self.assertRaises(OSError):
                persona.fetch_robots('https://www.example.com')
            self.assertFalse(persona.allowed('https://www.example.com/fishing/', {}))
            with self.assertRaises(BlockingIOError, msg='nothing connected to this computer'):
                listener.accept()

        # A public answer is connected to as it was checked; one private answer among public ones refuses the name.
        public = (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.215.14', 443))
        for answers, reached in (([public], ('93.184.215.14', 443)), ([public, here[0]], None)):
            with mock.patch.object(persona.socket, 'getaddrinfo', return_value=answers), \
                    mock.patch.object(persona.socket, 'create_connection', side_effect=OSError('stopped here')) as connect:
                with self.assertRaises(OSError):
                    persona.fetch_robots('https://www.example.com')
            self.assertEqual(connect.call_args[0][0] if connect.called else None, reached)

    def test_a_session_keeps_to_its_minutes_and_reads_only_the_persona_pages(self):
        who = dict(persona.check(GOOD), key='lawn-bowls-fanatic')
        for minutes in (1, 3, 10):
            pages = persona.plan(who, minutes, random.Random(4))
            self.assertTrue(pages)
            self.assertLessEqual(sum(seconds for url, seconds in pages), minutes * 60)
            self.assertTrue(all(url in who['sites'] and seconds >= 20 for url, seconds in pages))
        self.assertEqual(persona.plan(who, 5, random.Random(9)), persona.plan(who, 5, random.Random(9)))

    def test_a_session_visits_what_is_allowed_and_records_counts_only(self):
        who = dict(persona.check(dict(GOOD, sites=GOOD['sites'] + ['https://broken.example.com/'])), key='lawn-bowls-fanatic')
        FakeBrowser.opened = []
        said = []
        with mock.patch.object(persona, 'plan', lambda who, minutes, rng: [(url, 30) for url in who['sites']]):  # every page, so each outcome is seen
            done = persona.session(who, 10, say=said.append, rng=random.Random(1), open_browser=FakeBrowser,
                                   fetch=lambda site: (403, '') if 'example.org' in site else (404, ''))
        self.assertEqual(done['left_alone'], ['https://www.example.org/clubs/'])
        self.assertEqual(done['failed'], ['https://broken.example.com/'])
        self.assertEqual(sorted(done['read']), ['https://news.example.net/bowls/', 'https://www.example.com/'])
        self.assertNotIn('https://www.example.org/clubs/', [url for url, seconds in FakeBrowser.opened])
        persona.record(self.state, done)
        self.assertEqual(self.state['persona']['runs'][0]['read'], 2)
        self.assertNotIn('example', json.dumps(self.state['persona']), 'the record holds counts, not addresses')
        self.assertEqual(persona.history(self.state)[0]['pages_read'], 2)
        with self.assertRaises(errors.Oops):
            persona.session(who, 0, open_browser=FakeBrowser)

    def test_the_command_line_lists_shows_and_explains(self):
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            self.assertEqual(cli.main(['persona']), 0)
            self.assertEqual(cli.main(['persona', 'show', 'tractor']), 0)
            self.assertEqual(cli.main(['persona', 'template']), 0)
            self.assertEqual(cli.main(['persona', 'status']), 0)
            self.assertEqual(cli.main(['persona', 'run']), 1, 'nothing worn yet and no name given')
            self.assertEqual(cli.main(['persona', 'add']), 1)
            self.assertEqual(cli.main(['persona', 'run', 'tractor', '--minutes', '0']), 1)
        text = shown.getvalue()
        self.assertIn('Vintage Tractor Collector', text)
        self.assertIn('never touched', text)
        self.assertIn('No persona worn yet', text)
        persona.check(json.loads(text[text.index('{'):text.index('}') + 1]))


class BrowserTests(FdbCase):
    """The tool's side of the browser's remote control, against a stand-in that speaks the same protocol."""

    STAND_IN = r'''
import json, os, sys
heard = open(sys.argv[1], 'a', encoding='utf-8')
def note(*what):
    heard.write(json.dumps(what) + '\n')
    heard.flush()
note('started with', sys.argv[2:])
pipes = [flag.split('=')[1].split(',') for flag in sys.argv if flag.startswith('--remote-debugging-io-pipes=')]
if pipes:
    import msvcrt
    ask, answer = msvcrt.open_osfhandle(int(pipes[0][0]), os.O_RDONLY), msvcrt.open_osfhandle(int(pipes[0][1]), 0)
else:
    ask, answer = 3, 4
def say(message):
    os.write(answer, json.dumps(message).encode() + b'\0')
rest = b''
while True:
    more = os.read(ask, 65536)
    if not more:
        note('hung up on')
        break
    *whole, rest = (rest + more).split(b'\0')
    for text in whole:
        asked = json.loads(text)
        note(asked['method'], asked.get('params'))
        result = {'Target.getTargets': {'targetInfos': [{'type': 'page', 'targetId': 'T1'}]}, 'Target.attachToTarget': {'sessionId': 'S1'},
                  'Browser.getWindowForTarget': {'windowId': 3}}.get(asked['method'], {})
        if asked['method'] == 'Browser.close':
            sys.exit(0)
        if asked['method'] == 'Page.navigate':
            if 'nowhere' in asked['params']['url']:
                result = {'errorText': 'net::ERR_NAME_NOT_RESOLVED'}
            say({'method': 'Page.javascriptDialogOpening', 'params': {'type': 'alert'}, 'sessionId': 'S1'})
        whole_answer = json.dumps({'id': asked['id'], 'result': result}).encode() + b' ' * 300 + b'\0'
        os.write(answer, whole_answer[:10])  # an answer arriving in two pieces is still one answer
        os.write(answer, whole_answer[10:])
        if asked['method'] == 'Page.navigate':
            say({'method': 'Page.loadEventFired', 'sessionId': 'S1'})
'''

    def stand_in(self):
        """A program that answers as a browser does, over the pipes it is handed, and writes down what it was told.
        Returns the command that starts it, a profile folder, and a way to read what it wrote."""
        script, log, profile = Path(self.folder.name, 'stand_in.py'), Path(self.folder.name, 'heard.txt'), Path(self.folder.name, 'profile')
        script.write_text(self.STAND_IN, encoding='utf-8')
        return [sys.executable, '-I', str(script), str(log)], profile, lambda: [tuple(json.loads(line)) for line in log.read_text(encoding='utf-8').splitlines()]

    def test_a_visit_opens_the_page_scrolls_and_declines_what_the_page_asks(self):
        command, profile, heard = self.stand_in()
        with browser.Browser(profile=profile, program=command) as window:
            self.assertTrue(window.visit('https://www.example.com/', 0.2, [0.5]))
            self.assertFalse(window.visit('https://nowhere.example.com/', 0.2, [0.5]))
            process = window.process
        self.assertIsNotNone(process.poll(), 'the browser is gone when the visit is over')
        heard = heard()
        methods = [what[0] for what in heard[1:]]
        self.assertIn(('Browser.setDownloadBehavior', {'behavior': 'deny'}), heard)
        self.assertIn(('Page.navigate', {'url': 'https://www.example.com/'}), heard)
        self.assertIn(('Page.handleJavaScriptDialog', {'accept': False}), heard)
        self.assertIn(('Browser.setWindowBounds', {'windowId': 3, 'bounds': {'windowState': 'minimized'}}), heard)
        self.assertEqual(methods[-1], 'Browser.close')
        allowed = {'Browser.getVersion', 'Browser.setDownloadBehavior', 'Target.getTargets', 'Target.attachToTarget', 'Page.enable', 'Browser.getWindowForTarget', 'Browser.setWindowBounds',
                   'Emulation.setFocusEmulationEnabled', 'Page.navigate', 'Page.handleJavaScriptDialog', 'Runtime.evaluate', 'Browser.close'}
        self.assertEqual(set(methods) - allowed, set(), 'the browser is never told to click, type or submit')
        scripts = [params['expression'] for what, params in heard[1:] if what == 'Runtime.evaluate']
        self.assertTrue(scripts and all(script.startswith('window.scrollBy(') for script in scripts))

    def test_the_browser_is_driven_over_a_pipe_of_its_own_and_never_over_a_port(self):
        """A port on this computer answers any program and any account on it: whoever finds it drives the browser,
        which can open the files of the person running the tool. A pipe is held by the tool and the browser only."""
        command, profile, heard = self.stand_in()
        with browser.Browser(profile=profile, program=command) as window:
            process = window.process
            window.wire.hang_up()  # as when the tool is cut short: nothing says goodbye
            self.assertEqual(process.wait(10), 0, 'a browser whose tool is gone leaves by itself')
        flags = heard()[0][1]
        self.assertIn('--remote-debugging-pipe', flags)
        self.assertFalse([flag for flag in flags if 'remote-debugging-port' in flag or 'remote-debugging-address' in flag])
        self.assertEqual(heard()[-1], ('hung up on',))
        self.assertFalse((profile / 'DevToolsActivePort').exists())

    def test_a_program_that_never_answers_is_said_in_plain_words(self):
        script = Path(self.folder.name, 'mute.py')
        script.write_text('import sys\n', encoding='utf-8')
        with self.assertRaises(errors.Oops):
            with browser.Browser(profile=Path(self.folder.name, 'profile'), program=[sys.executable, '-I', str(script)]):
                pass

    def test_no_browser_on_the_computer_is_said_in_plain_words(self):
        with mock.patch.dict(os.environ, {'FDB_BROWSER': str(Path(self.folder.name, 'nothing-here'))}):
            with self.assertRaises(errors.Oops):
                browser.find()
        self.assertTrue(storage.home().exists())
