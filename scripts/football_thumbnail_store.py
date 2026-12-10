"""Private WebP bucket. Only the serialized image job writes objects here."""
import threading
from urllib.parse import quote

import requests

WARNING = 4_000_000_000
LIMIT = 5_000_000_000


class Bucket:
    name = "football-identity-thumbnails"

    def __init__(self, url, key):
        self.base = url.rstrip("/") + "/storage/v1/"
        self.headers = {"apikey":key, "Authorization":"Bearer " + key}
        self.local = threading.local()

    def request(self, method, path, *, binary=False, **kwargs):
        if not hasattr(self.local, "session"):
            self.local.session = requests.Session()
        headers = dict(self.headers, **kwargs.pop("headers", {}))
        response = self.local.session.request(method, self.base + path, headers=headers,
                                              allow_redirects=False, timeout=(5, 45), **kwargs)
        if not 200 <= response.status_code < 300:
            raise RuntimeError(f"Private thumbnail storage returned HTTP {response.status_code}")
        return response.content if binary else response.json()

    def ensure_private(self):
        buckets = self.request("GET", "bucket")
        existing = next((row for row in buckets if row["id"] == self.name), None)
        if existing is None:
            self.request("POST", "bucket", json={"id":self.name,"name":self.name,"public":False,
                                                "allowed_mime_types":["image/webp"]})
            existing = self.request("GET", "bucket/" + self.name)
        if existing.get("id") != self.name or existing.get("public") is not False:
            raise ValueError("Expected the private thumbnail bucket")

    def inventory(self, page_size=100):
        bucket = self.request("GET", "bucket/" + self.name)
        if bucket.get("id") != self.name or bucket.get("public") is not False:
            raise ValueError("Expected the private thumbnail bucket")
        objects = {}
        folders = [""]
        seen = set()
        while folders:
            prefix = folders.pop()
            offset = 0
            while True:
                rows = self.request("POST", "object/list/" + self.name, json={
                    "prefix":prefix, "limit":page_size, "offset":offset, "sortBy":{"column":"name","order":"asc"}})
                if not isinstance(rows, list):
                    raise ValueError("Invalid storage inventory")
                for row in rows:
                    name = row["name"]
                    if not name or "/" in name:
                        raise ValueError("Invalid storage entry")
                    path = f"{prefix}/{name}" if prefix else name
                    if path in seen:
                        raise ValueError("Inconsistent storage inventory")
                    seen.add(path)
                    if row.get("id") is None and row.get("metadata") is None:
                        folders.append(path)
                        continue
                    metadata = row["metadata"]
                    size = metadata["size"]
                    if type(size) is not int or size < 0:
                        raise ValueError("Missing object size")
                    objects[path] = (size, str(metadata.get("eTag") or "").strip('"'))
                if len(rows) < page_size:
                    break
                offset += len(rows)
        return objects

    def read(self, key):
        return self.request("GET", f"object/authenticated/{self.name}/{quote(key)}", binary=True)

    def upload(self, key, data):
        self.request("POST", f"object/{self.name}/{quote(key)}", data=data,
                     headers={"content-type":"image/webp", "x-upsert":"true"})
