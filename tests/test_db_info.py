"""`/dbinfo` must name the region and the distance honestly."""

import asyncio
from unittest import IsolatedAsyncioTestCase, TestCase

from database.db_info import describe, region, render


class RegionParseTest(TestCase):
    def test_aws_atlas_hosts(self):
        self.assertEqual(region(['ip-10-0-1-2.eu-central-1.compute.internal:27017']), 'eu-central-1')
        self.assertEqual(region(['ac-ab12-shard-00-01.ap-south-1.mongodb.net:27017']), 'ap-south-1')

    def test_gcp_and_azure_hosts(self):
        self.assertEqual(region(['vm-1.europe-west3.c.example.internal']), 'europe-west3')
        self.assertEqual(region(['c0.germanywestcentral.cloudapp.azure.com']), 'germanywestcentral')

    def test_unknown_host_says_nothing(self):
        self.assertEqual(region(['cluster0.abcd.mongodb.net:27017', None]), '')


class RenderTest(TestCase):
    def row(self, label, ms, code, files):
        return {'label': label, 'latency_ms': ms, 'region': code, 'files': files, 'error': ''}

    def test_far_database_is_called_out(self):
        text = render([self.row('#1', 20, 'eu-central-1', 849123),
                       self.row('#2', 180, 'ap-south-1', 847140)], 'Frankfurt')
        self.assertIn('eu-central-1 (Frankfurt)', text)
        self.assertIn('849,123 files', text)
        self.assertIn('180 ms', text)
        self.assertIn('while the rest are next to the bot', text)

    def test_every_database_far_is_still_a_warning(self):
        # Real ru snapshot: three clusters at ~130-143 ms, no region in the hostname.
        text = render([self.row('#1', 143, '', 849385),
                       self.row('#2', 130, '', 847528),
                       self.row('#3', 130, '', 848091)], 'Frankfurt')
        self.assertIn('130–143 ms', text)
        self.assertIn('Every database answers in', text)
        self.assertIn('region unknown', text)
        self.assertIn('free speed-up', text)
        self.assertNotIn('same region as the bot', text)

    def test_a_geolocated_city_fills_in_for_the_region(self):
        rows = [self.row('#1', 20, '', 5)]
        rows[0]['city'] = 'Mumbai, India'
        self.assertIn('Mumbai, India', render(rows, 'Frankfurt'))

    def test_all_nearby_is_ok(self):
        text = render([self.row('#1', 20, 'eu-central-1', 10),
                       self.row('#2', 25, 'eu-west-3', 10)], 'Frankfurt')
        self.assertIn('same region as the bot', text)
        self.assertNotIn('free speed-up', text)

    def test_broken_database_still_renders(self):
        text = render([self.row('#1', 20, 'eu-central-1', 10),
                       {'label': '#2', 'error': 'timed out'}], 'Frankfurt')
        self.assertIn('timed out', text)
        self.assertIn('same region as the bot', text)

    def test_no_databases(self):
        self.assertEqual(render([], 'Frankfurt'), '')


class _DB:
    def __init__(self, host):
        self.host = host
        self.calls = []

    async def command(self, name, *args):
        self.calls.append(name)
        if name == 'hello':
            return {'me': self.host, 'hosts': [self.host]}
        if name == 'collStats':
            return {'count': 5}
        return {'ok': 1}


class _Col:
    def __init__(self, host):
        self.database = _DB(host)
        self.name = 'mn_files'


class DescribeTest(IsolatedAsyncioTestCase):
    def test_reports_latency_region_and_files(self):
        rows = asyncio.get_event_loop().run_until_complete(
            describe([_Col('ip-1.eu-central-1.compute.internal')], samples=1)
        )
        self.assertEqual(rows[0]['region'], 'eu-central-1')
        self.assertEqual(rows[0]['files'], 5)
        self.assertIsInstance(rows[0]['latency_ms'], int)

    def test_a_dead_database_is_reported_not_raised(self):
        class Dead:
            async def command(self, name, *args):
                raise RuntimeError('cluster asleep')

        class DeadCol:
            database = Dead()
            name = 'mn_files'

        rows = asyncio.get_event_loop().run_until_complete(
            describe([DeadCol()], samples=1))
        self.assertIn('asleep', rows[0]['error'])


class CityLookupTest(IsolatedAsyncioTestCase):
    """When the hostname hides the region, the address is geolocated."""

    async def test_city_from_first_provider(self):
        from database.db_info import _city_of

        async def opener(url):
            return {'city': 'Mumbai', 'country_name': 'India'}

        self.assertEqual(await _city_of('10.0.0.9', opener=opener), 'Mumbai, India')

    async def test_second_provider_is_tried_then_unknown(self):
        from database.db_info import _city_of

        calls = []

        async def opener(url):
            calls.append(url)
            if 'ipapi.co' in url:
                raise RuntimeError('429')
            return {'country': 'Singapore'}

        self.assertEqual(await _city_of('10.0.0.10', opener=opener), '')
        self.assertEqual(len(calls), 2)

    async def test_no_host_is_not_an_error(self):
        from database.db_info import _city_of

        self.assertEqual(await _city_of(''), '')
