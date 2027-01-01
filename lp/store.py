"""Saves observations. Uses Supabase when secrets are set, otherwise a temporary local folder."""
import json
import sqlite3
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

import requests
import streamlit as st

FIELDS = ["id", "created_at", "region_state", "area_id", "area_name", "observer", "observed_at", "kind",
          "cloud", "moon", "nelm", "stars", "bg_index", "exposure", "iso", "fnumber", "photo_hash",
          "image_path", "status", "counts", "reasons"]
BUCKET = "sky-photos"


def _now():
    return datetime.now(timezone.utc).isoformat()


class LocalStore:
    persistent = False

    def __init__(self):
        self.root = Path(tempfile.gettempdir()) / "lightmap_demo"
        self.lock = threading.Lock()

    def _db(self):
        (self.root / "img").mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.root / "obs.db", timeout=20)
        db.row_factory = sqlite3.Row
        db.execute(f"create table if not exists observations ({', '.join(FIELDS)}, unique(photo_hash))")
        return db

    def add(self, row, jpeg):
        with self.lock:
            if self.exists(row["photo_hash"]):
                raise ValueError("This photo has already been submitted.")
            rid = uuid.uuid4().hex
            path = f"{rid}.jpg"
            (self.root / "img" / path).write_bytes(jpeg)
            full = {**row, "id": rid, "created_at": _now(), "image_path": path, "status": "pending"}
            with self._db() as db:
                db.execute(f"insert into observations ({', '.join(FIELDS)}) values ({', '.join('?' * len(FIELDS))})",
                           [full.get(k) for k in FIELDS])

    def exists(self, photo_hash):
        with self._db() as db:
            return db.execute("select 1 from observations where photo_hash=?", (photo_hash,)).fetchone() is not None

    def list(self, status, limit=1000):
        with self._db() as db:
            q = "select * from observations where status=? order by created_at desc limit ?"
            return [dict(r) for r in db.execute(q, (status, limit))]

    def set_status(self, row, status):
        with self._db() as db:
            db.execute("update observations set status=? where id=?", (status, row["id"]))
        if status == "rejected":
            (self.root / "img" / row["image_path"]).unlink(missing_ok=True)

    def image(self, path):
        file = self.root / "img" / path
        return file.read_bytes() if file.exists() else None


class SupabaseStore:
    persistent = True

    def __init__(self, url, key):
        self.url = url.rstrip("/")
        self.headers = {"apikey": key}
        if key.startswith("eyJ"):          # old style service_role key also needs this header
            self.headers["Authorization"] = f"Bearer {key}"

    def _req(self, method, path, **kw):
        headers = {**self.headers, **kw.pop("headers", {})}
        r = requests.request(method, self.url + path, headers=headers, timeout=30, **kw)
        if r.status_code >= 400:
            raise RuntimeError(f"Database error {r.status_code}: {r.text[:200]}")
        return r

    def add(self, row, jpeg):
        if self.exists(row["photo_hash"]):
            raise ValueError("This photo has already been submitted.")
        rid = uuid.uuid4().hex
        path = f"{rid}.jpg"
        self._req("POST", f"/storage/v1/object/{BUCKET}/{path}", data=jpeg, headers={"Content-Type": "image/jpeg"})
        full = {**row, "id": rid, "created_at": _now(), "image_path": path, "status": "pending"}
        try:
            self._req("POST", "/rest/v1/observations", data=json.dumps(full),
                      headers={"Content-Type": "application/json", "Prefer": "return=minimal"})
        except Exception:
            self._req("DELETE", f"/storage/v1/object/{BUCKET}/{path}")
            raise

    def exists(self, photo_hash):
        r = self._req("GET", "/rest/v1/observations", params={"photo_hash": f"eq.{photo_hash}", "select": "id"})
        return bool(r.json())

    def list(self, status, limit=1000):
        r = self._req("GET", "/rest/v1/observations",
                      params={"status": f"eq.{status}", "order": "created_at.desc", "limit": limit, "select": "*"})
        return r.json()

    def set_status(self, row, status):
        self._req("PATCH", "/rest/v1/observations", params={"id": f"eq.{row['id']}"},
                  data=json.dumps({"status": status}), headers={"Content-Type": "application/json"})
        if status == "rejected":
            self._req("DELETE", f"/storage/v1/object/{BUCKET}/{row['image_path']}")

    def image(self, path):
        try:
            return self._req("GET", f"/storage/v1/object/{BUCKET}/{path}").content
        except Exception:
            return None


def secret(name, default=None):
    try:
        return st.secrets.get(name, default)
    except Exception:
        return default


@st.cache_resource
def get_store():
    url, key = secret("SUPABASE_URL"), secret("SUPABASE_KEY")
    return SupabaseStore(url, key) if url and key else LocalStore()
