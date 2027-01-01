"""The /stats detail line per database: files + free space, nothing else."""

from unittest import TestCase

from stats_report import message, render

CAP = 536_870_912


def row(label, files, data, indexes, name='mn_files'):
    return {'label': label, 'name': name, 'documents': files, 'data': data,
            'indexes': indexes, 'error': ''}


class StatsRenderTest(TestCase):
    def test_one_short_line_per_database(self):
        rows = [row('#1', 849_000, 269_000_000, {'file_name_text': 168_000_000})]
        text = render(rows, CAP)
        self.assertIn('#1 · 849,000 files · 95 MB free', text)
        self.assertNotIn('data', text)
        self.assertNotIn('%', text)
        self.assertNotIn('k files', text)

    def test_total_files_and_free(self):
        rows = [
            row('#1', 849_000, 269_000_000, {'a': 168_000_000}),
            row('#2', 847_000, 224_000_000, {'a': 168_000_000}),
            row('#3', 847_000, 224_000_000, {'a': 168_000_000}),
        ]
        text = render(rows, CAP)
        self.assertIn('Σ 2,543,000 files', text)
        self.assertIn('free', text)

    def test_without_a_known_cap_it_still_reports_files(self):
        text = render([row('#1', 10, 1_000_000, {'a': 500_000})], None)
        self.assertIn('#1 · 10 files', text)
        self.assertNotIn('free', text)

    def test_a_broken_database_does_not_break_the_block(self):
        rows = [row('#1', 10, 1_000, {'a': 1}),
                {'label': '#2', 'name': 'x', 'error': 'auth failed'}]
        text = render(rows, CAP)
        self.assertIn('auth failed', text)
        self.assertIn('Σ', text)

    def test_no_databases_means_no_block(self):
        self.assertEqual(render([], CAP), '')


class TotalsTest(TestCase):
    """`/stats` reads files and used bytes straight from collStats."""

    def test_totals_when_every_database_answered(self):
        from stats_report import message, totals

        files, used = totals([
            row('#1', 849_123, 269_000_000, {'a': 168_000_000}),
            row('#2', 847_140, 224_000_000, {'a': 168_000_000}),
        ])
        self.assertEqual(files, 1_696_263)
        self.assertEqual(used, 829_000_000)

    def test_one_failed_database_forces_the_exact_path(self):
        from stats_report import message, totals

        self.assertEqual(totals([row('#1', 10, 1, {'a': 1}),
                                 {'label': '#2', 'error': 'boom'}]), (None, None))
        self.assertEqual(totals([]), (None, None))



class StatsMessageTest(TestCase):
    """A silent database must still produce a message, never a silent command."""

    TEMPLATE = 'files {}\nusers {}\nchats {}\nused {}\nfree {}'

    def test_unknown_totals_are_printed_as_a_question_mark(self):
        text = message(self.TEMPLATE, None, None, None, '1 MB', '1 MB')
        self.assertIn('files ?', text)

    def test_numbers_keep_their_thousands_separator(self):
        text = message(self.TEMPLATE, 849_705, 12_485, 3_400, '1 MB', '1 MB')
        self.assertIn('849,705', text)

    def test_a_broken_detail_never_hides_the_totals(self):
        rows = [{'label': '#1', 'error': 'did not answer', 'indexes': {}, 'data': 0,
                 'documents': 0, 'caption_bytes': 0, 'name': 'mn_files'}]
        text = message(self.TEMPLATE, 1, 2, 3, '1 MB', '1 MB', rows, 536870912)
        self.assertIn('files 1', text)
        self.assertIn('did not answer', text)
