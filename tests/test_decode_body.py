import gzip

from utils.http_body import decode_body


def test_uses_declared_charset():
    raw = "café".encode("latin-1")
    assert decode_body(raw, "https://example.com/", "text/html; charset=iso-8859-1") == "café"


def test_no_charset_falls_back_to_utf8_with_replacement():
    raw = "café".encode("latin-1")
    decoded = decode_body(raw, "https://example.com/", "text/html")
    assert "\ufffd" in decoded


def test_gzipped_sitemap_is_decompressed_and_decoded():
    raw = gzip.compress(b"<urlset/>")
    assert decode_body(raw, "https://example.com/sitemap.xml.gz", "application/xml") == "<urlset/>"


def test_plain_body_is_returned_as_text():
    assert decode_body(b"<urlset/>", "https://example.com/sitemap.xml", "application/xml") == "<urlset/>"


def test_unknown_charset_falls_back_to_utf8():
    raw = "café".encode("utf-8")
    assert decode_body(raw, "https://example.com/", "text/html; charset=not-a-charset") == "café"
