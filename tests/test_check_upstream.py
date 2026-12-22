"""The look at the original project's changes: compared piece by piece, their test replies read but never run."""

import contextlib
import importlib.util
import io
import json
import subprocess
from pathlib import Path
from unittest import mock

from .support import FdbCase

TOOL = Path(__file__).resolve().parent.parent / 'tools' / 'check_upstream.py'
spec = importlib.util.spec_from_file_location('check_upstream', TOOL)
look = importlib.util.module_from_spec(spec)
spec.loader.exec_module(look)

THEIR_TESTS = '''
class ReplyTests(FdbCase):
    def test_replies(self):
        start = 'Thank you. '
        for text, kind in ((start + 'We have deleted your data.', 'done'), ('Hello.', 'unclear')):
            with self.subTest(text):
                self.assertEqual(replies.classify(text), kind, text)
        self.assertNotIn(replies.classify('Hello again.'), ('done', 'no_record'))
        made = make_a_reply()
        self.assertEqual(replies.classify(made), 'done')
        self.assertEqual(replies.classify('Hello.', learned), 'done')
        self.assertEqual(replies.classify('Quixotic zebra.'), 'refused')
'''


class PieceTests(FdbCase):
    def test_a_change_is_sorted_by_what_we_have_of_it(self):
        before = 'A = 1\nB = 1\nC = 1\ndef gone(): pass\ndef quiet(): return 1\n'
        after = 'A = 2\nB = 2\nC = 2\nD = 2\ndef quiet():\n    # only a comment\n    return 1\n'
        ours = 'A = 1\nB = 9\nC = 2\n'
        self.assertEqual(look.compare(before, after, ours), {'A': 'easy', 'B': 'look', 'C': 'have', 'D': 'new', 'gone': 'have'})
        self.assertEqual(look.compare('def f(): return "fuck_data_brokers"', 'def f(): return 2', 'def f(): return "anti_data_broker"'), {'f': 'easy'})
        self.assertEqual(look.compare(None, 'def f(): pass', None), {'f': 'new'})
        self.assertEqual(look.group_of({'A': 'easy', 'B': 'look'}, []), 'look')
        self.assertEqual(look.group_of({'A': 'have'}, [('text',)]), 'replies')
        self.assertEqual(look.group_of({}, []), 'other')

    def test_their_replies_are_read_and_nothing_of_theirs_is_run(self):
        found = look.examples(THEIR_TESTS)
        self.assertEqual(found, {('Thank you. We have deleted your data.', 'is', ('done',)), ('Hello.', 'is', ('unclear',)),
                                 ('Hello again.', 'is not', ('done', 'no_record')), ('Quixotic zebra.', 'is', ('refused',))})
        self.assertEqual(look.read_differently(found), [('Quixotic zebra.', 'is', ('refused',), 'unclear')])
        self.assertEqual(look.read_differently({('We have deleted your data.', 'is', ('suppressed',))}), [], 'an opt-out counts as done here')
        self.assertEqual(look.examples('not python ('), set())


class ReportTests(FdbCase):
    """Against a small project made here, never the network."""

    def setUp(self):
        super().setUp()
        self.root = Path(self.folder.name, 'project')
        (self.root / 'tools').mkdir(parents=True)
        self.git('init', '-q')
        self.start = self.commit('Start', {'src/fuck_data_brokers/a.py': 'A = 1\nB = 1\n'})
        self.fits = self.commit('Fits', {'src/fuck_data_brokers/a.py': 'A = 2\nB = 1\n'})
        self.replies = self.commit('Replies', {'tests/test_replies.py': THEIR_TESTS})
        self.docs = self.commit('Docs `now`', {'README.md': 'words'})
        self.git('update-ref', look.REF, 'HEAD')
        ours = self.root / 'src' / 'anti_data_broker'
        ours.mkdir(parents=True)
        (ours / 'a.py').write_text('A = 1\nB = 5\n', encoding='utf-8')
        for name, value in (('ROOT', self.root), ('DECIDED', self.root / 'tools' / 'upstream.json'), ('REPORT', self.root / 'build' / 'report.md')):
            patch = mock.patch.object(look, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        look.DECIDED.write_text(json.dumps({'start': self.start, 'decided': {}}), encoding='utf-8')

    def git(self, *words):
        return subprocess.run(['git', '-c', 'user.name=T', '-c', 'user.email=t', '-c', 'commit.gpgsign=false', '-c', 'core.autocrlf=false', *words],
                              cwd=str(self.root), capture_output=True, text=True, check=True).stdout.strip()

    def commit(self, title, files):
        for name, text in files.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text, encoding='utf-8')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', title)
        return self.git('rev-parse', 'HEAD')

    def run_tool(self, *words):
        shown = io.StringIO()
        with contextlib.redirect_stdout(shown):
            look.main(['--offline', *words])
        return shown.getvalue()

    def test_what_is_new_is_grouped_and_what_was_decided_is_not_shown_again(self):
        self.assertIn('3 changes since our copy split off, 3 not decided on yet, 0 put off', self.run_tool())
        report = look.REPORT.read_text(encoding='utf-8')
        self.assertIn('Replies ours reads differently (1)', report)
        self.assertIn('Changes to code we have not touched (1)', report)
        self.assertIn('fits as it is: `a.A`', report)
        self.assertIn('"Quixotic zebra." theirs: refused, ours: unclear', report)
        self.assertIn("Docs 'now'", report)
        self.assertIn('Quixotic zebra.', self.run_tool('replies'))
        self.run_tool('skip', self.replies[:8], '--why', 'ours is right')
        self.run_tool('later', self.fits[:8], '--why', 'after the release')
        self.assertIn('3 changes since our copy split off, 1 not decided on yet, 1 put off', self.run_tool())
        report = look.REPORT.read_text(encoding='utf-8')
        self.assertNotIn('Quixotic', report)
        self.assertIn('Fits: after the release', report)
        self.assertNotIn('Quixotic', self.run_tool('replies'))
        kept = json.loads(look.DECIDED.read_text(encoding='utf-8'))
        self.assertEqual((kept['decided'][self.replies]['what'], kept['decided'][self.replies]['why']), ('skip', 'ours is right'))

    def test_a_merge_counts_only_when_it_was_edited(self):
        def merge(name, edit):
            self.git('checkout', '-q', '-b', name)
            self.commit('From ' + name, {'src/fuck_data_brokers/' + name + '.py': 'X = 1\n'})
            self.git('checkout', '-q', '-')
            self.commit('Meanwhile ' + name, {'other-' + name: 'x'})
            self.git('merge', '-q', '--no-ff', '--no-commit', name)
            return self.commit('Merge ' + name, {'src/fuck_data_brokers/a.py': edit} if edit else {})

        self.git('checkout', '-q', '-f', self.docs)
        self.git('checkout', '-q', '-b', 'theirs')
        merge('plain', '')
        edited = merge('edited', 'A = 3\nB = 1\n')
        self.git('update-ref', look.REF, 'theirs')
        files = look.Files()
        try:
            found = {c['title']: c for c in look.study({'start': self.start, 'decided': {}}, files)}
        finally:
            files.close()
        self.assertIn('From plain', found)
        self.assertIn('From edited', found)
        self.assertNotIn('Merge plain', found)
        self.assertEqual((found['Merge edited']['id'], found['Merge edited']['pieces']), (edited, {'a.A': 'look'}))

    def test_a_commit_that_is_not_there_changes_nothing(self):
        before = look.DECIDED.read_bytes()
        with self.assertRaises(SystemExit):
            self.run_tool('take', 'abcdef1')
        self.assertEqual(look.DECIDED.read_bytes(), before)
