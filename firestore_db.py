"""
firestore_db.py - Firebase Cloud Firestore data layer for ReClaim.

When FIREBASE_CREDENTIALS points to a valid Firebase Admin SDK service account
JSON file, all collections (users, categories, items, matches, claims, messages,
notifications) are stored in Google Cloud Firestore.

Speed design (every Firestore call is a network round-trip of ~0.5-1.5s, so the
app never waits on one while serving a page):
  * All collections are loaded in PARALLEL at startup into memory.
  * Reads are served from memory instantly.
  * Writes update memory immediately and are saved to Firestore by ONE background
    writer thread, in order (write-behind). They are flushed when the app exits.
  * Stale collections are refreshed in the background (stale-while-revalidate),
    so a request never blocks on a reload.

When running offline tests (TESTING=True) or before you add your Firebase JSON
key, it falls back to a local JSON file with the same collection/document shape.
"""
import atexit
import base64
import json
import logging
import os
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

from flask import current_app

log = logging.getLogger(__name__)

COLLECTIONS = ("users", "categories", "items", "matches", "claims", "messages", "notifications")


# ------------------------------------------------------------------
# Helpers to serialize dates, datetimes, and binary AI embeddings
# ------------------------------------------------------------------
def _encode_value(val):
    if isinstance(val, datetime):
        return {"_rc_type": "datetime", "v": val.isoformat()}
    if isinstance(val, date):
        return {"_rc_type": "date", "v": val.isoformat()}
    if isinstance(val, (bytes, bytearray)):
        return {"_rc_type": "bytes", "v": base64.b64encode(bytes(val)).decode("ascii")}
    return val


def _decode_value(val):
    if isinstance(val, dict) and "_rc_type" in val:
        t, v = val["_rc_type"], val["v"]
        if t == "datetime":
            return datetime.fromisoformat(v)
        if t == "date":
            return date.fromisoformat(v)
        if t == "bytes":
            return base64.b64decode(v.encode("ascii"))
    return val


def _encode_doc(data):
    return {k: _encode_value(v) for k, v in data.items()}


def _decode_doc(data):
    return {k: _decode_value(v) for k, v in data.items()}


# ------------------------------------------------------------------
# Real Google Cloud Firestore backend (in-memory cache + write-behind)
# ------------------------------------------------------------------
class FirestoreBackend:
    REFRESH_AFTER = 45.0   # seconds before a collection is refreshed in the background

    def __init__(self, cred_path):
        import firebase_admin
        from firebase_admin import credentials, firestore

        if not firebase_admin._apps:
            cred = credentials.Certificate(cred_path)
            firebase_admin.initialize_app(cred)
        self.client = firestore.client()
        self.mode = "firestore"

        self._lock = threading.RLock()
        self._cache = {}          # collection -> {str(id): doc}
        self._cache_ts = {}       # collection -> monotonic time of last load
        self._counters = {}       # collection -> last issued id
        self._refreshing = set()
        self._seq = 0             # increments on every local write
        self._touched = {}        # (collection, id) -> seq of last local write
        self._queue = queue.Queue()

        self._writer = threading.Thread(target=self._writer_loop, name="firestore-writer", daemon=True)
        self._writer.start()
        atexit.register(self.flush)

        self._preload()

    # ---------- loading ----------
    def _fetch(self, collection):
        bucket = {}
        for snap in self.client.collection(collection).stream():
            bucket[str(snap.id)] = _decode_doc(snap.to_dict())
        return bucket

    def _preload(self):
        """Load every collection (and the id counters) at once, in parallel."""
        def load(col):
            return col, self._fetch(col)

        with ThreadPoolExecutor(max_workers=len(COLLECTIONS) + 1) as pool:
            counters_future = pool.submit(lambda: {
                s.id: int(s.to_dict().get("seq", 0))
                for s in self.client.collection("_counters").stream()
            })
            results = list(pool.map(load, COLLECTIONS))
            counters = counters_future.result()
        with self._lock:
            for col, bucket in results:
                self._cache[col] = bucket
                self._cache_ts[col] = time.monotonic()
            self._counters.update(counters)

    def _ensure_loaded(self, collection):
        with self._lock:
            if collection not in self._cache:
                self._cache[collection] = self._fetch(collection)
                self._cache_ts[collection] = time.monotonic()
                return
            stale = (time.monotonic() - self._cache_ts.get(collection, 0)) > self.REFRESH_AFTER
            if stale and collection not in self._refreshing:
                self._refreshing.add(collection)
                self._queue.put(("refresh", collection))

    # ---------- background writer ----------
    def _writer_loop(self):
        while True:
            job = self._queue.get()
            try:
                kind = job[0]
                if kind == "set":
                    _, col, doc_id, data = job
                    self.client.collection(col).document(str(doc_id)).set(_encode_doc(data))
                elif kind == "delete":
                    _, col, doc_id = job
                    self.client.collection(col).document(str(doc_id)).delete()
                elif kind == "counter":
                    _, col, n = job
                    self.client.collection("_counters").document(col).set({"seq": n})
                elif kind == "refresh":
                    self._do_refresh(job[1])
            except Exception as exc:   # never let one failure kill the writer
                log.error("Firestore background job %s failed: %s", job[:3], exc)
                print(f"[ReClaim] Firestore background job failed: {job[0]} {exc}", flush=True)
                if job[0] == "refresh":
                    with self._lock:
                        self._refreshing.discard(job[1])
            finally:
                self._queue.task_done()

    def _do_refresh(self, collection):
        with self._lock:
            start_seq = self._seq
        fresh = self._fetch(collection)
        with self._lock:
            # Keep anything written locally after this fetch began (it is newer than the snapshot)
            for (col, doc_id), seq in self._touched.items():
                if col == collection and seq > start_seq:
                    local = self._cache.get(collection, {}).get(doc_id)
                    if local is None:
                        fresh.pop(doc_id, None)
                    else:
                        fresh[doc_id] = local
            self._cache[collection] = fresh
            self._cache_ts[collection] = time.monotonic()
            self._refreshing.discard(collection)

    def flush(self, timeout=15):
        """Block until all queued writes have reached Firestore (called on exit)."""
        end = time.monotonic() + timeout
        while self._queue.unfinished_tasks and time.monotonic() < end:
            time.sleep(0.05)

    # ---------- public API ----------
    def next_id(self, collection):
        self._ensure_loaded(collection)
        with self._lock:
            highest = max((int(k) for k in self._cache[collection]), default=0)
            nxt = max(self._counters.get(collection, 0), highest) + 1
            self._counters[collection] = nxt
        self._queue.put(("counter", collection, nxt))
        return nxt

    def get(self, collection, doc_id):
        self._ensure_loaded(collection)
        with self._lock:
            doc = self._cache[collection].get(str(doc_id))
            return dict(doc) if doc is not None else None

    def set(self, collection, doc_id, data):
        self._ensure_loaded(collection)
        with self._lock:
            self._seq += 1
            self._touched[(collection, str(doc_id))] = self._seq
            self._cache[collection][str(doc_id)] = dict(data)
        self._queue.put(("set", collection, doc_id, dict(data)))

    def delete(self, collection, doc_id):
        self._ensure_loaded(collection)
        with self._lock:
            self._seq += 1
            self._touched[(collection, str(doc_id))] = self._seq
            self._cache[collection].pop(str(doc_id), None)
        self._queue.put(("delete", collection, doc_id))

    def all(self, collection):
        self._ensure_loaded(collection)
        with self._lock:
            return [dict(v) for v in self._cache[collection].values()]


# ------------------------------------------------------------------
# Local JSON fallback (used in pytest or before Firebase key is added)
# ------------------------------------------------------------------
class LocalJsonBackend:
    def __init__(self, path=None):
        self.path = path
        self.mode = "local"
        self._data = {"_counters": {}}
        if path and os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    self._data = json.load(f)
            except (OSError, json.JSONDecodeError):
                self._data = {"_counters": {}}

    def _flush(self):
        if not self.path:
            return
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self._data, f)

    def flush(self, timeout=0):
        pass

    def next_id(self, collection):
        counters = self._data.setdefault("_counters", {})
        nxt = int(counters.get(collection, 0)) + 1
        counters[collection] = nxt
        self._flush()
        return nxt

    def get(self, collection, doc_id):
        raw = self._data.get(collection, {}).get(str(doc_id))
        return _decode_doc(raw) if raw is not None else None

    def set(self, collection, doc_id, data):
        self._data.setdefault(collection, {})[str(doc_id)] = _encode_doc(data)
        self._flush()

    def delete(self, collection, doc_id):
        col = self._data.get(collection, {})
        if str(doc_id) in col:
            del col[str(doc_id)]
            self._flush()

    def all(self, collection):
        return [_decode_doc(v) for v in self._data.get(collection, {}).values()]


# ------------------------------------------------------------------
# Attach the right backend to the Flask app
# ------------------------------------------------------------------
def init_store(app):
    """Connect to Firebase Cloud Firestore when credentials exist; else local fallback."""
    cred_cfg = app.config.get("FIREBASE_CREDENTIALS", "")
    candidates = []
    if cred_cfg:
        if os.path.isabs(cred_cfg):
            candidates.append(cred_cfg)
        else:
            candidates.append(os.path.join(app.root_path, cred_cfg))
            candidates.append(os.path.join("/etc/secrets", cred_cfg))
    cred_path = next((p for p in candidates if os.path.isfile(p)), "")

    if not app.config.get("USE_LOCAL_STORE") and cred_path:
        store = FirestoreBackend(cred_path)
        print(f"[ReClaim] Connected to Firebase Cloud Firestore ({cred_path}).", flush=True)
        app.logger.info("Connected to Firebase Cloud Firestore (%s).", cred_path)
    else:
        json_path = None if app.config.get("TESTING") else os.path.join(
            app.config["INSTANCE_DIR"], "local_firestore.json"
        )
        store = LocalJsonBackend(json_path)
        if not app.config.get("TESTING"):
            print(
                "[ReClaim] Firebase key not found at "
                f"'{cred_cfg}' — using local JSON store until you add firebase-service-account.json.",
                flush=True,
            )

    app.extensions["reclaim_store"] = store
    return store


def get_store():
    return current_app.extensions["reclaim_store"]
