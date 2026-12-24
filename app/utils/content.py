from hashlib import sha256


def content_digest(content: str | bytes) -> str:
    body = content.encode("utf-8") if isinstance(content, str) else content
    return sha256(body).hexdigest()
