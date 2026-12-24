from utils.content import content_digest


def test_content_digest_is_sha256():
    assert content_digest("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_content_digest_matches_utf8_bytes():
    text = "café"
    assert content_digest(text) == content_digest(text.encode("utf-8"))
