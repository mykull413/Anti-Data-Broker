"""Driving a browser already on the computer: Chrome, Edge, Brave or Chromium, in a profile folder of the tool's own.

Nothing is installed. The browser is started with its own built-in remote control switched on, answering only over a
pipe that this tool holds (no port is opened, so nothing else on the computer can reach it), and with a separate
profile folder: the browser refuses remote control of your everyday profile, and that is right, because your logins
live there. So a persona never sees your cookies, your history or your accounts."""

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import errors, storage


NAMES = {  # where each browser lives: Windows, macOS, and the command names tried on any system
    'Chrome': (r'Google\Chrome\Application\chrome.exe', 'Google Chrome.app/Contents/MacOS/Google Chrome', ('google-chrome', 'google-chrome-stable')),
    'Edge': (r'Microsoft\Edge\Application\msedge.exe', 'Microsoft Edge.app/Contents/MacOS/Microsoft Edge', ('microsoft-edge', 'microsoft-edge-stable')),
    'Brave': (r'BraveSoftware\Brave-Browser\Application\brave.exe', 'Brave Browser.app/Contents/MacOS/Brave Browser', ('brave-browser', 'brave')),
    'Chromium': (r'Chromium\Application\chrome.exe', 'Chromium.app/Contents/MacOS/Chromium', ('chromium', 'chromium-browser')),
}
NONE_FOUND = ('A persona needs Chrome, Edge, Brave or Chromium on this computer, and none was found. Install one, or set '
              'FDB_BROWSER to the full path of the browser program. Firefox and Safari cannot be driven this way.')


def find():
    """The browser to drive, as (name, path). FDB_BROWSER names one outright; otherwise the first one found."""
    named = os.environ.get('FDB_BROWSER')
    if named:
        if not Path(named).is_file():
            raise errors.Oops('FDB_BROWSER points at ' + named + ', and there is no program there.')
        return Path(named).stem, named
    for name, (windows, mac, commands) in NAMES.items():
        folders = [os.environ.get(key) for key in ('PROGRAMFILES', 'PROGRAMFILES(X86)', 'LOCALAPPDATA')] if os.name == 'nt' else []
        places = [Path(folder) / windows for folder in folders if folder]
        if sys.platform == 'darwin':
            places += [Path('/Applications') / mac, Path.home() / 'Applications' / mac]
        places += [Path(found) for found in map(shutil.which, commands) if found]
        for place in places:
            if place.is_file():
                return name, str(place)
    raise errors.Oops(NONE_FOUND)


class Wire:
    """The browser's remote control over two pipes that only this tool and the browser it started hold: one message
    after another, each ended by a zero byte. Nothing listens on a port, so no other program or account on the
    computer can reach it."""

    def __init__(self, out, back):
        self.out, self.back, self.heard = out, back, queue.Queue()
        self.reader = threading.Thread(target=self.listen, daemon=True)
        self.reader.start()

    def listen(self):
        rest = b''
        while True:
            try:
                more = os.read(self.back, 65536)
            except OSError:
                more = b''
            if not more:
                self.heard.put(None)  # the browser hung up
                return
            *whole, rest = (rest + more).split(b'\0')
            for message in whole:
                self.heard.put(message.decode('utf-8', 'replace'))

    def send(self, text):
        if self.out is None:
            raise OSError('the connection to the browser is closed')
        data = text.encode() + b'\0'
        while data:
            data = data[os.write(self.out, data):]

    def read(self, until):
        """The next message, or None when the moment `until` (time.monotonic) passes first."""
        try:
            message = self.heard.get(timeout=max(0, until - time.monotonic()))
        except queue.Empty:
            return None
        if message is None:
            self.heard.put(None)  # and it stays hung up for whoever asks next
            raise OSError('the browser closed the connection')
        return message

    def hang_up(self):
        """Stop talking. A browser started this way leaves when its pipe closes, so one can never be left behind."""
        if self.out is not None:
            try:
                os.close(self.out)
            except OSError:
                pass
            self.out = None

    def close(self):
        self.hang_up()
        self.reader.join(5)
        if not self.reader.is_alive():
            try:
                os.close(self.back)
            except OSError:
                pass


def launch(command, flags):
    """Start the browser holding the far ends of two new pipes, and return it with the Wire on the near ends."""
    theirs_in, out = os.pipe()
    back, theirs_out = os.pipe()
    quiet = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        if os.name == 'nt':  # Ctrl+C reaches the tool, which then closes the browser properly: hence a group of its own
            import msvcrt
            handles = [msvcrt.get_osfhandle(theirs_in), msvcrt.get_osfhandle(theirs_out)]
            for handle in handles:
                os.set_handle_inheritable(handle, True)
            process = subprocess.Popen(command + ['--remote-debugging-pipe', '--remote-debugging-io-pipes=' + str(handles[0]) + ',' + str(handles[1])] + flags,
                                       startupinfo=subprocess.STARTUPINFO(lpAttributeList={'handle_list': handles}),  # these two and nothing else of ours
                                       creationflags=subprocess.CREATE_NEW_PROCESS_GROUP, **quiet)
        else:
            def as_three_and_four():  # where a browser looks for its pipes
                import fcntl
                high = [fcntl.fcntl(end, fcntl.F_DUPFD, 10) for end in (theirs_in, theirs_out)]
                os.dup2(high[0], 3)
                os.dup2(high[1], 4)
                for end in high:
                    os.close(end)
            # Nothing else of ours goes along: Python opens every file closed to the programs it starts. Naming 3 and 4
            # as files to keep would have Python prepare whatever this process holds under those numbers, which on a
            # Mac can be something a started program never receives, and the start then fails.
            process = subprocess.Popen(command + ['--remote-debugging-pipe'] + flags, preexec_fn=as_three_and_four, close_fds=False, start_new_session=True, **quiet)
    except BaseException:
        os.close(out)
        os.close(back)
        raise
    finally:
        os.close(theirs_in)
        os.close(theirs_out)
    return process, Wire(out, back)


START_WAIT = 30  # seconds for the browser to come up
LOAD_WAIT = 30  # seconds for a page to load before the reading starts anyway


class Browser:
    """One browser window with one tab, for the length of a `with` block. It is closed on the way out, however the
    block ends."""

    def __init__(self, show=False, profile=None, program=None):
        self.show, self.profile, self.program = show, Path(profile or storage.home() / 'persona-browser'), program
        self.process = self.wire = self.tab = None
        self.sent, self.events = 0, []

    def __enter__(self):
        try:
            self.start()
        except BaseException:
            self.__exit__()
            raise
        return self

    def start(self):
        self.profile.mkdir(parents=True, exist_ok=True)
        storage.only_you(self.profile, 0o700)
        name, command = (Path(self.program).stem, [self.program]) if isinstance(self.program, str) else (Path(self.program[0]).stem, list(self.program)) if self.program else find()
        command = [command] if isinstance(command, str) else command
        self.process, self.wire = launch(command, [
            '--user-data-dir=' + str(self.profile), '--no-first-run', '--no-default-browser-check', '--window-size=1200,900',
            '--disable-features=msImplicitSignin',  # Edge would otherwise sign the new profile in with the Windows account
            '--disable-background-timer-throttling', '--disable-renderer-backgrounding', '--disable-backgrounding-occluded-windows', 'about:blank'])
        self.sent += 1
        try:
            self.wire.send(json.dumps({'id': self.sent, 'method': 'Browser.getVersion'}))
            up = self.wire.read(time.monotonic() + START_WAIT)
        except OSError:
            up = None
        if up is None:
            raise errors.Oops(name + ' did not start within ' + str(START_WAIT) + ' seconds. Nothing was visited. Close any window of it this tool left open and try again.')
        self.call('Browser.setDownloadBehavior', {'behavior': 'deny'}, quiet=True)  # a persona never downloads anything
        pages = [found['targetId'] for found in self.call('Target.getTargets').get('targetInfos', []) if found.get('type') == 'page']
        target = pages[0] if pages else self.call('Target.createTarget', {'url': 'about:blank'})['targetId']  # the window opens with one blank tab: that is the tab
        self.tab = self.call('Target.attachToTarget', {'targetId': target, 'flatten': True})['sessionId']
        self.call('Page.enable', tab=True)
        if not self.show:  # out of the way; the page is told it is still being looked at
            window = self.call('Browser.getWindowForTarget', {'targetId': target}, quiet=True).get('windowId')
            if window is not None:
                self.call('Browser.setWindowBounds', {'windowId': window, 'bounds': {'windowState': 'minimized'}}, quiet=True)
            self.call('Emulation.setFocusEmulationEnabled', {'enabled': True}, tab=True, quiet=True)

    def call(self, method, params=None, tab=False, quiet=False, wait=30):
        """Ask the browser for one thing and return its answer. `quiet` is for the niceties: a browser that cannot
        do one carries on without it."""
        self.sent += 1
        mine, until = self.sent, time.monotonic() + wait
        try:
            self.wire.send(json.dumps(dict({'id': mine, 'method': method, 'params': params or {}}, **({'sessionId': self.tab} if tab else {}))))
            while True:
                text = self.wire.read(until)
                if text is None:
                    raise OSError('no answer to ' + method)
                got = json.loads(text)
                if got.get('id') == mine:
                    if 'error' in got:
                        raise OSError(method + ': ' + str(got['error'].get('message', '')))
                    return got.get('result') or {}
                self.heard(got)
        except (OSError, ValueError) as problem:
            if quiet:
                return {}
            raise errors.Oops('The browser stopped answering (' + str(problem) + '). Whatever was visited before this is recorded.')

    def heard(self, event):
        if event.get('method') == 'Page.javascriptDialogOpening':  # a page asking something: leaving is allowed, everything else is declined
            self.sent += 1
            self.wire.send(json.dumps({'id': self.sent, 'method': 'Page.handleJavaScriptDialog', 'sessionId': self.tab,
                                       'params': {'accept': event.get('params', {}).get('type') == 'beforeunload'}}))
        elif 'method' in event:
            self.events.append(event['method'])

    def listen(self, seconds, event=None):
        """Let time pass while hearing what the browser reports. True as soon as `event` is among it."""
        until = time.monotonic() + seconds
        while event not in self.events:
            try:
                text = self.wire.read(until)
            except OSError as problem:
                raise errors.Oops('The browser was closed (' + str(problem) + '). Whatever was visited before this is recorded.')
            if text is None:
                return False
            try:
                self.heard(json.loads(text))
            except ValueError:
                pass
        return True

    def visit(self, url, seconds, scrolls=()):
        """Open one page and read it for `seconds`: wait, scroll down a little, wait. False when the page would not
        open. Nothing is clicked, typed or submitted, ever."""
        self.events = []
        if self.call('Page.navigate', {'url': url}, tab=True).get('errorText'):
            return False
        self.listen(LOAD_WAIT, 'Page.loadEventFired')
        scrolls = list(scrolls) or [0.6] * max(1, int(seconds // 8))
        for part in scrolls:
            self.listen(seconds / len(scrolls))
            self.call('Runtime.evaluate', {'expression': 'window.scrollBy({top: Math.round(innerHeight * ' + str(float(part)) + '), behavior: "smooth"})'}, tab=True, quiet=True, wait=5)
        return True

    def __exit__(self, *problem):
        if self.wire:
            try:
                self.sent += 1
                self.wire.send(json.dumps({'id': self.sent, 'method': 'Browser.close'}))
                until = time.monotonic() + 5  # hang up only after the browser has: hanging up first can lose the goodbye
                while self.wire.read(until) is not None:
                    pass
            except OSError:
                pass
            self.wire.hang_up()
        if self.process:
            try:
                self.process.wait(10)
            except subprocess.TimeoutExpired:
                self.process.kill()
        if self.wire:
            self.wire.close()
        return False
