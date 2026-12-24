"""Decode HTTP response bodies to text.

Crawled pages and sitemaps can be gzipped and can declare a non-UTF-8 charset
in their Content-Type header. Both cases are handled here so every caller gets
a `str` back.
"""
import gzip
import re

_CHARSET_RE = re.compile(r'charset\s*=\s*["\']?([\w.-]+)', re.IGNORECASE)


def decode_body(raw: bytes, url: str, content_type: str) -> str:
    """Decompress a gzipped body, then decode it using the declared charset.

    Falls back to UTF-8 with replacement characters when no charset is declared,
    the charset is unknown, or the bytes do not match it.
    """
    content_type = (content_type or '').lower()
    is_gzipped = (
        'gzip' in content_type
        or (url.endswith('.gz') and raw.startswith(b'\x1f\x8b'))
    )
    if is_gzipped:
        raw = gzip.decompress(raw)

    match = _CHARSET_RE.search(content_type)
    charset = match.group(1) if match else 'utf-8'
    try:
        return raw.decode(charset, errors='replace')
    except LookupError:
        return raw.decode('utf-8', errors='replace')
