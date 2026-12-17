"""How long each step of a mail check took, kept in logs/inbox-timings.log. A check holds the tool's lock while it
runs, so a slow one makes every other click wait ("Another run of this tool is still working"); this log shows where
the time went. Only the names of steps (connect, login, select INBOX, search, fetch) and seconds are written: never
an address, a subject or anything else from your mail."""

import time

from . import clock, storage

LOG = 'inbox-timings.log'
KEEP = 300  # lines kept: the oldest go first


class Stopwatch:
    def __init__(self, what):
        self.what, self.began, self.when, self.steps = what, time.monotonic(), clock.now(), []

    def timed(self, step, call, *args, **kwargs):
        start = time.monotonic()
        try:
            return call(*args, **kwargs)
        finally:
            self.steps.append((step, time.monotonic() - start))

    def lines(self, problem=''):
        """One line for the whole check, then each kind of step: how often, how long in all, the longest once."""
        total = time.monotonic() - self.began
        moment = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.when))
        out = ['%s  %s: %.1fs%s' % (moment, self.what, total, ('  (stopped: ' + str(problem)[:120] + ')') if problem else '')]
        kinds = {}
        for step, seconds in self.steps:
            count, whole, longest = kinds.get(step, (0, 0.0, 0.0))
            kinds[step] = (count + 1, whole + seconds, max(longest, seconds))
        for step, (count, whole, longest) in kinds.items():
            out.append('    %-28s %7.1fs' % (step, whole) + ('  in %d, longest %.1fs' % (count, longest) if count > 1 else ''))
        if self.steps:  # reading and matching what came back, and the tool's own work, between the commands
            out.append('    %-28s %7.1fs' % ('everything else', max(0.0, total - sum(seconds for _, seconds in self.steps))))
        return out

    def write(self, problem=''):
        """Added to the log; a log that cannot be written never stops the check."""
        try:
            folder = storage.home() / 'logs'
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / LOG
            old = path.read_text(encoding='utf-8', errors='replace').splitlines() if path.exists() else []
            path.write_text('\n'.join((old + self.lines(problem))[-KEEP:]) + '\n', encoding='utf-8')
        except OSError:
            pass


class TimedBox:
    """A mailbox connection whose every command is timed. It behaves as the connection does."""

    def __init__(self, box, watch, where):
        self._box, self._watch, self._where = box, watch, where

    def __getattr__(self, name):
        thing = getattr(self._box, name)
        if name.startswith('_') or not callable(thing):
            return thing
        def call(*args, **kwargs):
            step = name + (' ' + str(args[0]).strip('"')[:30] if name == 'select' and args else '')
            return self._watch.timed(self._where + step, thing, *args, **kwargs)
        return call

    def __enter__(self):
        self._box.__enter__()
        return self

    def __exit__(self, *problem):
        return self._box.__exit__(*problem)
