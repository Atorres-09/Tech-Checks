#!/usr/bin/env python3
"""
health_check.py — Simple service health checker.

Features:
- Sends an HTTP GET request to a given URL.
- Returns status (✅ / ❌) and response time in ms.
- Handles timeouts and errors gracefully.
"""

import requests
import time


def health_check(url: str, timeout: int = 3) -> str:
    start = time.time()
    try:
        r = requests.get(url, timeout=timeout)
        elapsed = int((time.time() - start) * 1000)
        if r.ok:
            return f"{url} ✅ {r.status_code} ({elapsed}ms)"
        else:
            return f"{url} ❌ {r.status_code} ({elapsed}ms)"
    except Exception as e:
        elapsed = int((time.time() - start) * 1000)
        return f"{url} ❌ Error: {e} ({elapsed}ms)"


if __name__ == "__main__":
    urls = [
        "https://httpbin.org/get",
        "https://www.google.com",
        "https://thisurldoesnotexist.tld",
    ]
    for u in urls:
        print(health_check(u))
