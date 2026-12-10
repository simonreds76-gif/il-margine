"""Private WebP bucket. Only the serialized image job writes objects here."""
import html
import re
import threading
from urllib.parse import quote, unquote

import requests

WARNING = 4_000_000_000
LIMIT = 5_000_000_000


class StorageError(ValueError):
    def __init__(self, stage, status, detail):
        super().__init__(f"Thumbnail storage {stage} (HTTP {status if status is not None else 'unavailable'}): {detail}")


def safe_message(response, secret):
    try:
        body = response.json()
    except ValueError:
        body = response.text
    if isinstance(body, dict) and not body.get("message") and isinstance(body.get("error"), dict):
        body = body["error"]
    if isinstance(body, dict):
        body = next((body[k] for k in ("message", "error_description", "error", "code")
                     if isinstance(body.get(k), str) and body[k]), "")
    if not isinstance(body, str) or not body:
        return "No storage error message supplied"
    msg = html.unescape(unquote(body)).replace("\\/", "/")
    if secret:
        msg = msg.replace(secret, "[redacted]")
    msg = re.sub(r"""https?://[^\s<>"']+|[^\s<>"']*\?[^\s<>"']+""", "[URL]", msg, flags=re.I)
    msg = re.sub(r"(?i)\b(?:set-)?cookie\s*:[^\r\n]*", "[redacted]", msg)
    msg = re.sub(r"\b(?:bearer|basic)\s+[^\s,;\"']+", "[redacted]", msg, flags=re.I)
    msg = re.sub(r"""(?ix)\b(?:[\w-]*(?:token|secret|password|signature)|(?:api|service.role)[_-]?key|
                 authorization|credential)\b["']?\s*[:=]\s*(?:"[^"]*"|'[^']*'|[^\s,;]+)""", "[redacted]", msg)
    msg = re.sub(r"\beyJ[\w-]*\.[\w-]+\.[\w-]+|\bsb_(?:secret|publishable)_[\w-]+", "[redacted]", msg)
    return " ".join("".join(ch if ch.isprintable() else " " for ch in msg).split())[:300]


class Bucket:
    name = "football-identity-thumbnails"

    def __init__(self, url, key):
        self.base = url.rstrip("/") + "/storage/v1/"
        self.headers = {"apikey":key, "Authorization":"Bearer " + key}
        self.local = threading.local()

    def request(self, method, path, *, stage="request", binary=False, **kwargs):
        if not hasattr(self.local, "session"):
            self.local.session = requests.Session()
        headers = dict(self.headers, **kwargs.pop("headers", {}))
        try:
            response = self.local.session.request(method, self.base + path, headers=headers,
                                                  allow_redirects=False, timeout=(5, 45), **kwargs)
        except requests.RequestException as exc:
            # Transport errors may contain the complete signed request URL.
            status = exc.response.status_code if exc.response is not None else None
            detail = (safe_message(exc.response, self.headers["apikey"]) if exc.response is not None
                      else f"Transport failure ({type(exc).__name__})")
            raise StorageError(stage, status, detail) from None
        self.local.status = response.status_code
        if not 200 <= response.status_code < 300:
            raise StorageError(stage, response.status_code, safe_message(response, self.headers["apikey"]))
        try:
            return response.content if binary else response.json()
        except ValueError:
            raise StorageError(stage, response.status_code, "Invalid JSON response") from None

    @property
    def last_status(self):
        return getattr(self.local, "status", None)

    def invalid(self, stage, detail):
        return StorageError(stage, self.last_status, detail)

    def ensure_private(self):
        buckets = self.request("GET", "bucket", stage="bucket-list")
        if not isinstance(buckets, list) or not all(isinstance(row, dict) and "id" in row for row in buckets):
            raise self.invalid("bucket-list", "Invalid bucket listing")
        existing = next((row for row in buckets if row["id"] == self.name), None)
        if existing is None:
            self.request("POST", "bucket", stage="bucket-create", json={"id":self.name,"name":self.name,"public":False,
                                                "allowed_mime_types":["image/webp"]})
            existing = self.request("GET", "bucket/" + self.name, stage="bucket-check")
        self.check_private(existing)

    def check_private(self, bucket):
        if not isinstance(bucket, dict) or bucket.get("id") != self.name or bucket.get("public") is not False:
            raise self.invalid("bucket-check", "Expected the private thumbnail bucket")

    def inventory(self, page_size=100):
        self.check_private(self.request("GET", "bucket/" + self.name, stage="bucket-check"))
        objects = {}
        folders = [""]
        seen = set()
        while folders:
            prefix = folders.pop()
            offset = 0
            while True:
                rows = self.request("POST", "object/list/" + self.name, stage="inventory", json={
                    "prefix":prefix, "limit":page_size, "offset":offset, "sortBy":{"column":"name","order":"asc"}})
                if not isinstance(rows, list):
                    raise self.invalid("inventory", "Invalid storage inventory")
                for row in rows:
                    name = row.get("name") if isinstance(row, dict) else None
                    if not isinstance(name, str) or not name or "/" in name:
                        raise self.invalid("inventory", "Invalid storage entry")
                    path = f"{prefix}/{name}" if prefix else name
                    if path in seen:
                        raise self.invalid("inventory", "Inconsistent storage inventory")
                    seen.add(path)
                    if row.get("id") is None and row.get("metadata") is None:
                        folders.append(path)
                        continue
                    metadata = row.get("metadata")
                    size = metadata.get("size") if isinstance(metadata, dict) else None
                    if type(size) is not int or size < 0:
                        raise self.invalid("inventory", "Missing object size")
                    objects[path] = (size, str(metadata.get("eTag") or "").strip('"'))
                if len(rows) < page_size:
                    break
                offset += len(rows)
        return objects

    def remove(self, keys):
        self.request("DELETE", "object/" + self.name, stage="takedown-remove", json={"prefixes": keys})

    def read(self, key):
        return self.request("GET", f"object/authenticated/{self.name}/{quote(key)}", stage="read", binary=True)

    def upload(self, key, data):
        self.request("POST", f"object/{self.name}/{quote(key)}", stage="upload", data=data,
                     headers={"content-type":"image/webp", "x-upsert":"true"})
