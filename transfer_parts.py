"""Resumable, disk-backed staging on a single service instance."""
import hashlib
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from flask import jsonify, request, send_file
from media_transport import MediaError

PART = 8 * 1024 * 1024
LIFETIME = 2 * 3600


class Staging:
    def __init__(self, root, transport, limit):
        self.root = Path(root)
        self.transport = transport
        self.limit = limit
        self.work = ThreadPoolExecutor(max_workers=2)
        self.lock = threading.RLock()
        self.sources = {}
        self.writing = set()
        self.slots = threading.BoundedSemaphore(2)
        self._clean()
        threading.Thread(target=self._sweep, daemon=True).start()

    def _clean(self):
        with self.lock:
            cutoff = time.time() - LIFETIME
            for file in self.root.glob("parts-*.bin"):
                key = file.stem[6:]
                if key not in self.writing and file.stat().st_mtime < cutoff:
                    file.unlink(missing_ok=True)
            for key, record in list(self.sources.items()):
                if record.get("until", float("inf")) < time.time():
                    del self.sources[key]
                    self._file(key).unlink(missing_ok=True)

    def _sweep(self):
        while True:
            time.sleep(300)
            self._clean()

    def _file(self, key):
        return self.root / ("parts-" + key + ".bin")

    def _download(self, key, chat, mid, size):
        file = self._file(key)
        try:
            suffix = self.transport.download(chat, mid, file, size)
            data = {"suffix":suffix, "size":file.stat().st_size}
        except Exception as exc:
            file.unlink(missing_ok=True)
            data = {"error":str(exc) if isinstance(exc, MediaError) else "Cannot read Telegram video. Check permissions or forward it privately."}
        finally:
            self.slots.release()
        with self.lock:
            data["until"] = time.time() + (60 if "error" in data else LIFETIME)
            self.sources[key] = data

    def source(self, jid, chat, mid, size):
        key = "in-" + jid
        with self.lock:
            if key not in self.sources:
                if request.method == "GET":
                    return jsonify(error="Start via POST /edit/source"),404
                if not self.slots.acquire(False):
                    return jsonify(error="Busy"),429
                if shutil.disk_usage(self.root).free < (size or 500_000_000) + PART:
                    self.slots.release()
                    return jsonify(error="Not enough temporary space"),507
                self.sources[key] = {}
                self.work.submit(self._download, key, chat, mid, size)
            item = self.sources[key]
            if not item:
                return jsonify(status="downloading",retry_after=5),202,{"Retry-After":"5"}
            if "error" in item:
                return jsonify(error=item["error"]),422
            file = self._file(key)
            item["until"] = time.time() + LIFETIME
            file.touch()
            return send_file(file, download_name="source"+item["suffix"], as_attachment=True,
                             conditional=True, etag=False, max_age=0)

    def offset(self, jid):
        file = self._file("out-" + jid)
        return file.stat().st_size if file.exists() else 0

    def chunk(self, jid):
        key = "out-" + jid
        file = self._file(key)
        if request.method == "GET":
            return jsonify(offset=self.offset(jid),max_chunk=PART,limit=self.limit)
        if request.mimetype != "application/octet-stream":
            return jsonify(error="Use application/octet-stream"),415
        length = request.content_length
        offset = request.headers.get("Upload-Offset",type=int)
        if offset is None or offset < 0 or not length:
            return jsonify(error="Supply Upload-Offset and Content-Length"),400
        if length > PART or offset + length > self.limit:
            return jsonify(error="Part or video too large"),413
        with self.lock:
            if key in self.writing or offset != self.offset(jid):
                return jsonify(error="Check offset",offset=self.offset(jid)),409
            if shutil.disk_usage(self.root).free < length + PART:
                return jsonify(error="Not enough space"),507
            self.writing.add(key)
        try:
            block = request.get_data(cache=False)
            if len(block) != length:
                return jsonify(error="Short part"),400
            with file.open("ab") as f:
                f.write(block)
            return jsonify(offset=offset+length)
        finally:
            with self.lock:
                self.writing.remove(key)

    def finish(self, jid, submit, caption, data):
        key = "out-" + jid
        file = self._file(key)
        with self.lock:
            if key in self.writing or not file.exists():
                return jsonify(error="No complete upload"),409
            self.writing.add(key)
        try:
            if not isinstance(data,dict) or set(data) - {"size","sha256","caption"}:
                return jsonify(error="Expected size, sha256 and optional caption"),400
            if shutil.disk_usage(self.root).free < self.offset(jid) + PART:
                return jsonify(error="Not enough space"),507
            with file.open("rb") as f:
                if data.get("size") != self.offset(jid) or data.get("sha256") != hashlib.file_digest(f,"sha256").hexdigest():
                    return jsonify(error="Size or checksum mismatch"),409
                f.seek(0)
                result, status = submit(jid,caption,source=f,upload_only=True)
            if status in (200,202):
                file.unlink(missing_ok=True)
            return jsonify(result),status
        finally:
            with self.lock:
                self.writing.remove(key)
