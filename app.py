"""One fixed Telegram destination. Run one worker per service."""
import hashlib
import hmac
import ipaddress
import os
import re
import socket
import sqlite3
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

import requests
from requests_toolbelt import MultipartEncoder
from media_transport import LargeFiles, UPLOAD, MAX_BYTES
from flask import Flask, jsonify, request, g
from werkzeug.exceptions import RequestEntityTooLarge

app = Flask(__name__)
TOKEN = os.getenv("BOT_TOKEN", "").strip()
CHAT = os.getenv("DEFAULT_CHAT_ID", "").strip()
KEY = os.getenv("WEBHOOK_API_KEY", "").strip()
# Optional, independent credential for direct MP4 uploads. Only its digest is deployed.
UPLOAD_DIGEST = os.getenv("VIDEO_UPLOAD_KEY_SHA256", "").strip().lower()
UPLOAD_CHAT = os.getenv("VIDEO_UPLOAD_CHAT_ID", "").strip()
BASE = (os.getenv("TELEGRAM_API_BASE") or "https://api.telegram.org/bot" + TOKEN).rstrip("/")
media = LargeFiles(TOKEN, UPLOAD_CHAT)
LIMIT = int(os.getenv("MAX_VIDEO_BYTES", str(MAX_BYTES if media.enabled else UPLOAD)))
if not 1 <= LIMIT <= MAX_BYTES or (not media.enabled and urlsplit(BASE).hostname == "api.telegram.org" and LIMIT > UPLOAD):
    raise ValueError("Check MAX_VIDEO_BYTES and TELEGRAM_API_BASE")
ROOT = Path(os.getenv("JOB_DIR") or tempfile.mkdtemp(prefix="tg-jobs-"))
ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
DB = ROOT / "jobs.sqlite"
HOSTS = {h.strip().lower() for h in os.getenv("ALLOWED_DOWNLOAD_HOSTS", "").split(",") if h.strip()}
app.config.update(MAX_CONTENT_LENGTH=LIMIT + 131072, MAX_FORM_PARTS=8, MAX_FORM_MEMORY_SIZE=131072)
pool = ThreadPoolExecutor(max_workers=2)
slots = threading.BoundedSemaphore(4)
lock = threading.Lock()

def sql(query, args=()):
    with closing(sqlite3.connect(DB, timeout=10)) as db, db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute(query, args)]

sql("CREATE TABLE IF NOT EXISTS jobs(job_id TEXT PRIMARY KEY,status TEXT, message_id INTEGER, detail TEXT, updated INTEGER)")
sql("UPDATE jobs SET status='unknown',detail='Process restarted. Check Telegram before resending.' WHERE status IN ('queued','sending','downloading')")
for part in ROOT.glob('tg-*.part'):
    part.unlink(missing_ok=True)

def ready():
    return bool(TOKEN and re.fullmatch(r'-?[0-9]+', CHAT) and KEY and KEY != TOKEN)

def fetch(jid):
    rows = sql("SELECT * FROM jobs WHERE job_id=?", (jid,))
    return rows[0] if rows else {"status":"not_found"}

def mark(jid, status, detail="", mid=None):
    sql("UPDATE jobs SET status=?, detail=?, message_id=?, updated=? WHERE job_id=?",
        (status, detail, mid, int(time.time()), jid))

class Invalid(Exception):
    pass

def allowed(url):
    if not isinstance(url, str) or len(url)>16384 or '\\' in url or any(ord(i)<=32 for i in url):
        return False
    try:
        p = urlsplit(url)
        host = p.hostname or ""
        return (p.scheme=="https" and p.port in (443,None) and p.username is None
                and host.isascii() and p.netloc.lower() in (host, host+":443")
                and (host.endswith(".oaiusercontent.com") or host in HOSTS))
    except ValueError:
        return False

def copy_video(stream, target):
    total=0
    start=time.monotonic()
    with open(target, "wb") as out:
        for chunk in stream:
            total+=len(chunk)
            if total>LIMIT:
                raise Invalid("Video too large")
            if time.monotonic()-start>3600:
                raise Invalid("Transfer timed out")
            out.write(chunk)
    with open(target,"rb") as v:
        head=v.read(12)
    if total<24 or head[4:8]!=b"ftyp":
        raise Invalid("Expected an MP4 file")

def download(url, path):
    host=urlsplit(url).hostname
    if not allowed(url) or not all(ipaddress.ip_address(info[4][0]).is_global
                                   for info in socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)):
        raise Invalid("Download host not allowed")
    with requests.Session() as client:
        client.trust_env=False
        with client.get(url,stream=True,allow_redirects=False,timeout=(12,60)) as res:
            if res.status_code!=200:
                raise Invalid("File link unavailable or expired")
            if int(res.headers.get("Content-Length","0"))>LIMIT:
                raise Invalid("Video too large")
            copy_video(res.iter_content(262144),path)

def deliver(jid,path,caption,url,destination):
    attempted=False
    try:
        if url:
            mark(jid,"downloading")
            download(url,path)
        mark(jid,"sending")
        if path.stat().st_size > UPLOAD and media.enabled:
            def sending():
                nonlocal attempted
                attempted = True
            mid = media.send(destination, path, caption, sending)
            mark(jid,"sent",mid=mid)
            return
        with open(path,"rb") as f:
            form=MultipartEncoder(fields={"chat_id":destination,"caption":caption,"supports_streaming":"true",
                "video":("Final.mp4",f,"video/mp4")})
            attempted=True
            resp=requests.post(BASE+"/sendVideo",data=form,headers={"Content-Type":form.content_type},
                               timeout=(15,300),allow_redirects=False)
            payload=resp.json()
        result=payload.get("result") or {}
        mid=result.get("message_id")
        if (resp.status_code==200 and payload.get("ok") is True and isinstance(mid,int)
            and mid>0 and str(result.get("chat",{}).get("id"))==destination):
            mark(jid,"sent",mid=mid)
        elif payload.get("ok") is False and 400<=resp.status_code<500:
            mark(jid,"failed","Telegram rejected request (HTTP %d)"%resp.status_code)
        else:
            mark(jid,"unknown","Check Telegram before resending")
    except Invalid as e:
        mark(jid,"failed",str(e))
    except Exception:
        mark(jid,"unknown" if attempted else "failed",
             "Check Telegram before resending" if attempted else "File transfer failed. Check connection and group permissions")
    finally:
        try:
            path.unlink(missing_ok=True)
        finally:
            slots.release()

def submit(jid,caption="",url=None,source=None,*,upload_only=False):
    if not ready():
        return {"error":"Service not configured"},503
    if not isinstance(jid,str) or not re.fullmatch("[a-zA-Z0-9_-]{8,96}",jid):
        return {"error":"Use an 8-96 character job_id (letters, digits, _ or -)"},400
    if not isinstance(caption,str) or len(caption)>1024:
        return {"error":"Invalid caption"},400
    if not caption.strip():
        caption = "🎬 MH Edit • တည်းဖြတ်ပြီး ဗီဒီယို"
    if source is None and not allowed(url):
        return {"error":"Use an approved direct HTTPS download host or POST /upload"},400
    destination = UPLOAD_CHAT if upload_only else CHAT
    with lock:
        prev=fetch(jid)
        if prev["status"]!="not_found":
            return prev,200
        if not slots.acquire(False):
            return {"error":"Busy"},429
        try:
            sql("DELETE FROM jobs WHERE updated<? AND status IN ('sent','failed','unknown')",(int(time.time())-604800,))
            sql("INSERT INTO jobs VALUES(?,?,?,?,?)",(jid,"queued",None,"",int(time.time())))
        except Exception:
            slots.release()
            raise
    path=ROOT/("tg-"+jid+".part")
    handed_off=False
    try:
        if source is not None:
            copy_video(iter(lambda:source.read(262144),b""),path)
        pool.submit(deliver,jid,path,caption,url,destination)
        handed_off=True
        return {"job_id":jid,"status":"queued"},202
    except Invalid as e:
        mark(jid,"failed",str(e))
        return {"error":str(e),"job_id":jid},413 if "too large" in str(e) else 400
    except Exception:
        mark(jid,"failed","Queue error")
        return {"error":"Queue error"},503
    finally:
        if not handed_off:
            slots.release()
            path.unlink(missing_ok=True)

@app.before_request
def guard():
    if request.endpoint in {"health","incoming","instructions","source","result"}:
        return
    if not ready():
        return jsonify(error="Service not configured"),503
    auth=request.headers.get("Authorization","")
    supplied=auth[7:] if auth.startswith("Bearer ") else request.headers.get("X-API-Key","")
    if hmac.compare_digest(supplied.encode(),KEY.encode()):
        return
    if (len(supplied) < 32 or not re.fullmatch(r"[0-9a-f]{64}", UPLOAD_DIGEST)
            or hmac.compare_digest(supplied.encode(), TOKEN.encode())
            or not hmac.compare_digest(hashlib.sha256(supplied.encode()).hexdigest(), UPLOAD_DIGEST)):
        return jsonify(error="Unauthorized"),401
    if not re.fullmatch(r"-100[0-9]+", UPLOAD_CHAT):
        return jsonify(error="Upload group not configured"),503
    g.upload_only=True
    if request.endpoint=="job" and request.method=="GET":
        return
    if (request.path!="/upload" or request.method!="POST"
            or request.mimetype!="multipart/form-data"):
        return jsonify(error="Direct video upload only"),403
    if request.form.getlist("chat_id") != [UPLOAD_CHAT]:
        return jsonify(error="Destination locked"),403

@app.errorhandler(RequestEntityTooLarge)
def too_big(_):
    return jsonify(error="Upload too large"),413

@app.get("/health")
def health():
    return jsonify(status="ok" if ready() else "not_configured",version=8,inbox=inbox,media=media.state,upload_bytes=LIMIT),200 if ready() else 503

def storage_id(jid):
    # Keep receipts separate even when both clients send an identical MP4.
    if not getattr(g, "upload_only", False):
        return jid
    return "direct_" + hashlib.sha256((UPLOAD_CHAT+"|"+jid).encode()).hexdigest()

def receipt(data,jid):
    if "job_id" in data:
        data = dict(data,job_id=jid)
    return data

@app.get("/jobs/<jid>")
def job(jid):
    if not re.fullmatch("[a-zA-Z0-9_-]{8,96}",jid):
        return jsonify(status="not_found"),404
    data=receipt(fetch(storage_id(jid)),jid)
    return jsonify(data),404 if data["status"]=="not_found" else 200

@app.post("/upload")
@app.post("/webhook")
def send():
    if request.is_json:
        if request.content_length is None or request.content_length>65536:
            return jsonify(error="Invalid JSON size"),413
        data=request.get_json(silent=True)
        if not isinstance(data,dict):
            return jsonify(error="Expected JSON object"),400
        url=data.get("video_url")
        ref=data.get("openaiFileIdRefs")
        if ref is not None:
            if not isinstance(ref,list) or len(ref)!=1 or not isinstance(ref[0],dict) or url:
                return jsonify(error="Expected one MP4 file reference"),400
            url=ref[0].get("download_link")
        source=None
    else:
        data=request.form
        files=request.files.getlist("video")
        if len(files)!=1:
            return jsonify(error="One video field required"),400
        source=files[0].stream
        url=None
    upload_only = getattr(g,"upload_only",False)
    destination = UPLOAD_CHAT if upload_only else CHAT
    if str(data.get("chat_id") or destination)!=destination:
        return jsonify(error="Destination locked"),403
    jid=request.headers.get("Idempotency-Key") or data.get("job_id")
    if not jid:
        if source is not None:
            digest=hashlib.sha256()
            for block in iter(lambda:source.read(262144),b""):
                digest.update(block)
            source.seek(0)
            jid=digest.hexdigest()
        else:
            jid=hashlib.sha256(str(url).encode()).hexdigest()
    if not isinstance(jid,str) or not re.fullmatch("[a-zA-Z0-9_-]{8,96}",jid):
        return jsonify(error="Invalid job_id"),400
    result,code=submit(storage_id(jid),data.get("caption",""),url,source,upload_only=upload_only)
    return receipt(result,jid),code

from inbox import install
inbox=install(app,BASE,TOKEN,UPLOAD_CHAT,ready,submit,fetch,ROOT,media,LIMIT)

if __name__=="__main__":
    app.run(host="0.0.0.0",port=int(os.getenv("PORT","5000")),debug=False)
