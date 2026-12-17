import hashlib


def hash_api_key(raw_key: str) -> str:
    """只存哈希：库被拖走也不能直接拿去调接口。"""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
