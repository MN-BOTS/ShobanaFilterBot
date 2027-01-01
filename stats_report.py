"""Per-database detail for `/stats` (pure formatting, no database access)."""

def exact(value):
    """Exact count with separators — never 849k or 2.5M."""
    return f'{int(value or 0):,}'


def number(value, default='?'):
    """A total a silent database could not supply is printed as `?`, never crash."""
    if isinstance(value, int):
        return f'{value:,}'
    return str(value) if value else default


def size(value):
    """Binary units, matching the bot's existing `get_size` storage line."""
    if value is None:
        return '?'
    for unit, factor in (('GB', 1024 ** 3), ('MB', 1024 ** 2), ('kB', 1024)):
        if value >= factor:
            return f'{value / factor:.0f} {unit}' if unit != 'GB' else f'{value / factor:.2f} GB'
    return f'{value} B'


def _used(row):
    return (row.get('data') or 0) + sum((row.get('indexes') or {}).values())


def totals(rows):
    """(files, used bytes) for the whole cluster set, or (None, None).

    ``collStats`` already knows the document count and the space each database
    uses, so ``/stats`` does not need the expensive ``count_documents`` /
    ``dbStats`` round trips when every database answered.
    """
    if not rows or any(row.get('error') for row in rows):
        return None, None
    files = sum(row.get('documents') or 0 for row in rows)
    used = sum(_used(row) for row in rows)
    return files, used


def message(template, files, users, chats, used, free, rows=(), cap_bytes=None):
    """The `/stats` text: the totals, then one short line per database."""
    text = template.format(number(files), number(users), number(chats), used, free)
    try:
        text += render(rows, cap_bytes)
    except Exception:
        pass  # the per-database detail must never hide the totals
    return text


def render(rows, cap_bytes=None):
    """Short block: one line per database with its files and free space."""
    if not rows:
        return ''
    lines = ['', '🗄 <b>Databases</b>']
    files = 0
    freed = 0
    known = 0
    for row in rows:
        if row.get('error'):
            lines.append(f'• #{row.get("label", "?").lstrip("#")} — ⚠️ {str(row["error"])[:40]}')
            continue
        files += row.get('documents') or 0
        free = ''
        if cap_bytes:
            known += 1
            freed += max(cap_bytes - _used(row), 0)
            free = f' · {size(max(cap_bytes - _used(row), 0))} free'
        lines.append(
            f'• #{row.get("label", "?").lstrip("#")} · '
            f'{exact(row.get("documents"))} files{free}'
        )
    total = f'Σ {exact(files)} files'
    if known:
        total += f' · {size(freed)} free'
    lines.append(total)
    return '\n'.join(lines)
