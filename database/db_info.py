"""Where the media databases live, and how far away they are.

A search waits for the slowest shard, so a cluster in the wrong region costs
every user on every search. Atlas does not show the region through the
connection string, but the server's own ``hello`` reply does: AWS hosts look
like ``ip-10-0-1-2.eu-central-1.compute.internal`` and GCP hosts carry a
``europe-west3`` style name.
"""

import asyncio
import re
import socket
import time
from statistics import median

# A database answering slower than this is not next to the bot: a same-region
# Atlas round trip is ~20-40 ms, a neighbouring continent is 80-150 ms.
SAME_REGION_MS = 40
FAR_MS = 80

_AWS = re.compile(r'\b([a-z]{2}(?:-gov)?-[a-z]+-\d)\b')
_GCP = re.compile(r'\b((?:us|europe|asia|southamerica|australia|northamerica)-'
                  r'(?:central|east|west|north|south|northeast|southeast|northwest|southwest)\d)\b')
_AZURE = re.compile(r'\b(' + '|'.join(sorted([
    'germanywestcentral', 'germanynorth', 'westeurope', 'northeurope',
    'uksouth', 'francecentral', 'swedencentral', 'eastus', 'eastus2',
    'centralus', 'westus', 'westus2', 'centralindia', 'southindia',
    'southeastasia', 'eastasia', 'australiaeast', 'canadacentral',
], key=len, reverse=True)) + r')\b')

_CITIES = {
    'eu-central-1': 'Frankfurt', 'eu-central-2': 'Zurich', 'eu-west-1': 'Dublin',
    'eu-west-2': 'London', 'eu-west-3': 'Paris', 'eu-north-1': 'Stockholm',
    'eu-south-1': 'Milan', 'us-east-1': 'N. Virginia', 'us-east-2': 'Ohio',
    'us-west-1': 'N. California', 'us-west-2': 'Oregon', 'ca-central-1': 'Montreal',
    'sa-east-1': 'São Paulo', 'ap-south-1': 'Mumbai', 'ap-southeast-1': 'Singapore',
    'ap-southeast-2': 'Sydney', 'ap-northeast-1': 'Tokyo', 'ap-northeast-2': 'Seoul',
    'europe-west1': 'Belgium', 'europe-west2': 'London', 'europe-west3': 'Frankfurt',
    'europe-west4': 'Netherlands', 'europe-west6': 'Zurich', 'europe-north1': 'Finland',
    'europe-central2': 'Warsaw', 'us-central1': 'Iowa', 'us-east4': 'N. Virginia',
    'us-west1': 'Oregon', 'asia-south1': 'Mumbai', 'asia-southeast1': 'Singapore',
    'asia-east1': 'Taiwan', 'asia-northeast1': 'Tokyo', 'australia-southeast1': 'Sydney',
    'germanywestcentral': 'Frankfurt', 'germanynorth': 'Berlin',
    'westeurope': 'Netherlands', 'northeurope': 'Ireland', 'uksouth': 'London',
    'francecentral': 'Paris', 'swedencentral': 'Sweden', 'eastus': 'N. Virginia',
    'eastus2': 'N. Virginia', 'centralus': 'Iowa', 'westus': 'California',
    'westus2': 'Washington', 'centralindia': 'Pune', 'southindia': 'Chennai',
    'southeastasia': 'Singapore', 'eastasia': 'Hong Kong',
    'australiaeast': 'Sydney', 'canadacentral': 'Toronto',
}


def region(hints):
    """Best region code found in hostnames such as ``...eu-central-1...``."""
    for hint in hints:
        if not hint:
            continue
        text = str(hint).lower()
        for pattern in (_AWS, _GCP, _AZURE):
            found = pattern.search(text)
            if found:
                return found.group(1)
    return ''


def city(code):
    return _CITIES.get(code, '')


def _place(code):
    name = city(code)
    return f'{code} ({name})' if name else code


_CITY_CACHE = {}


async def _http_json(url, timeout=4):
    import aiohttp

    async with aiohttp.ClientSession() as session:
        async with session.get(url, timeout=timeout,
                               headers={'User-Agent': 'shobana-filterbot'}) as response:
            if response.status != 200:
                raise RuntimeError(f'HTTP {response.status}')
            return await response.json(content_type=None)


async def _city_of(host, opener=None):
    """Best-effort city for a server address, when the hostname hides the region.

    Atlas M0 hostnames often look like ``ac-ab12-shard-00-01.x.mongodb.net``
    with no region in them, so the address is resolved and looked up. Any
    failure (no DNS, no internet, rate limit) just means "unknown".
    """
    if not host:
        return ''
    if host in _CITY_CACHE:
        return _CITY_CACHE[host]
    opener = opener or _http_json
    try:
        ip = host
        if not re.match(r'^\d{1,3}(\.\d{1,3}){3}$', host):
            ip = await asyncio.get_event_loop().getaddrinfo(host, None, family=socket.AF_INET)
            ip = ip[0][4][0]
    except Exception:
        return ''
    place = ''
    for url in ('https://ipapi.co/%s/json/' % ip,
                'http://ip-api.com/json/%s?fields=status,city,country' % ip):
        try:
            data = await opener(url)
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        city_name = str(data.get('city') or '').strip()
        country = str(data.get('country_name') or data.get('country') or '').strip()
        if city_name:
            place = f'{city_name}, {country}' if country else city_name
            break
    _CITY_CACHE[host] = place
    return place


async def describe(collections, samples=3, geolocate=True):
    """Latency, region and file count for every media database."""
    rows = []
    for position, col in enumerate(collections, 1):
        row = {'label': f'#{position}', 'latency_ms': None, 'region': '',
               'files': None, 'error': ''}
        try:
            stamps = []
            for _ in range(max(1, samples)):
                started = time.perf_counter()
                await col.database.command('ping')
                stamps.append((time.perf_counter() - started) * 1000)
            row['latency_ms'] = round(median(stamps))
            hello = await col.database.command('hello')
            hints = [hello.get('me'), hello.get('primary')]
            hints.extend(hello.get('hosts') or ())
            row['region'] = region(hints)
            if not row['region'] and geolocate:
                try:
                    address = col.database.client.address
                except Exception:
                    address = None
                row['city'] = await _city_of(address[0] if address else '')
            stats = await col.database.command('collStats', col.name)
            row['files'] = stats.get('count')
        except Exception as exc:  # one unreachable database must not hide the rest
            row['error'] = str(exc)[:60]
        rows.append(row)
    return rows


def render(rows, bot_region=''):
    """Message block: one line per database plus a verdict on the distance."""
    if not rows:
        return ''
    header = '🗺 <b>Database geography</b>'
    if bot_region:
        header += f' · bot runs in <b>{bot_region}</b>'
    lines = [header, '']
    healthy = [row for row in rows if not row.get('error') and row.get('latency_ms') is not None]
    far = [row for row in healthy if row['latency_ms'] >= FAR_MS]

    for row in rows:
        label = row.get('label', '?')
        if row.get('error'):
            lines.append('• %s — ⚠️ %s' % (label, row['error']))
            continue
        place = _place(row.get('region') or '') or row.get('city') or 'region unknown'
        files = (f'{int(row["files"]):,} files'
                 if row.get('files') is not None else 'files unknown')
        marker = ' ⚠️' if row in far else ''
        lines.append('• %s · <b>%s ms</b> · %s · %s%s'
                     % (label, row.get('latency_ms'), place, files, marker))

    if far:
        names = ', '.join(row['label'] for row in far)
        low = min(row['latency_ms'] for row in far)
        high = max(row['latency_ms'] for row in far)
        span = '%s ms' % low if low == high else '%s–%s ms' % (low, high)
        lines.append('')
        if len(far) == len(healthy):
            lines.append('⚠️ Every database answers in <b>%s</b>. A database next to the '
                         'bot answers in under %s ms.' % (span, SAME_REGION_MS))
        else:
            lines.append('⚠️ %s answer in <b>%s</b> while the rest are next to the bot.'
                         % (names, span))
        lines.append('A search waits for the slowest one, so this distance is added to '
                     'every reply.')
        lines.append('Moving these clusters into the bot\'s region is the free speed-up.')
    elif healthy:
        lines.append('')
        lines.append('✅ All databases answer in under %s ms — same region as the bot.'
                     % FAR_MS)
    return '\n'.join(lines)
