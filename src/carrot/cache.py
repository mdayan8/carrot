"""On-disk cache so re-running a review on an unchanged diff costs nothing."""
import hashlib
import os
import time

CACHE_DIR = ".carrot-cache"


def cache_path(key):
    return os.path.join(CACHE_DIR, key)


def get(key, ttl_seconds=3600):
    path = cache_path(key)
    if not os.path.exists(path):
        return None
    if time.time() - os.path.getmtime(path) > ttl_seconds:
        return None
    return open(path).read()


def put(key, value):
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(cache_path(key), "w") as fh:
        fh.write(value)


def key_for(diff_text, model):
    return hashlib.md5((model + diff_text).encode()).hexdigest()


def hit_rate(hits, total):
    return hits / total * 100
