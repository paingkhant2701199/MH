"""Private Telegram intake, stateless 24-hour edit passes, and scoped group return."""
import os, time, json, re, threading, hmac, hashlib, tempfile, base64, binascii
from urllib.parse import urlsplit
from cryptography.fernet import Fernet, InvalidToken
import requests
from flask import request, jsonify, send_file

TTL=86400
MAX_IN=20_000_000
def select_video(media):
    """Prefer the original. Only consider alternate Telegram encodes of this video."""
    if media.get("file_size",0)<=MAX_IN:
        return media
    options=[q for q in (media.get("qualities") or []) if isinstance(q,dict)
             and q.get("file_id") and isinstance(q.get("file_size"),int)
             and 0<q["file_size"]<=MAX_IN]
    return max(options,key=lambda q:(q.get("width",0)*q.get("height",0),q["file_size"]),default=None)

def video_post(message):
    """Validate one post reference. Never request a user URL from the bot server."""
    urls=re.findall(r"https?://[^\s<>]+",message,flags=re.I)
    if len(urls)!=1:
        return None
    url=urls[0].rstrip(".,!။၊)]")
    if (not url.isascii() or len(url)>850 or chr(92) in url
            or any(ord(c)<33 or ord(c)==127 for c in url)):
        return None
    try:
        link=urlsplit(url)
    except ValueError:
        return None
    host=link.netloc.lower()
    if link.scheme!="https" or link.fragment or "//" in link.path:
        return None
    ok=False
    if host in ("vt.tiktok.com","vm.tiktok.com"):
        ok=re.fullmatch(r"/[A-Za-z0-9_-]{4,80}/?",link.path)
    elif host in ("www.tiktok.com","m.tiktok.com","tiktok.com"):
        ok=re.fullmatch(r"/(?:@[A-Za-z0-9._-]+/video/[0-9]+|t/[A-Za-z0-9_-]{4,80})/?",link.path)
    elif host in ("t.me","www.t.me"):
        ok=re.fullmatch(r"/(?:c/[0-9]+|(?:s/)?[a-zA-Z][a-zA-Z0-9_]{3,31})/(?:[0-9]+/)?[0-9]+/?",link.path)
    if not ok:
        return None
    return "https://"+host+link.path

def install(app, base, token, group, ready, submit, lookup, root):
    secret=os.getenv("EDIT_PASS_KEY","").strip()
    owner=os.getenv("EDIT_OWNER_ID","").strip()
    endpoint=os.getenv("EDIT_ORIGIN","").rstrip("/")
    bot=os.getenv("EDIT_BOT_ID","").strip()
    state={"status":"disabled"}
    if not (secret and ready() and re.fullmatch(r"[1-9][0-9]+",owner)
            and re.fullmatch(r"-100[0-9]+",group)
            and bot==token.split(":")[0] and re.fullmatch(r"[0-9]+",bot)
            and re.fullmatch(r"https://[a-z0-9-]+[.]onrender[.]com",endpoint)
            and base=="https://api.telegram.org/bot"+token):
        return state
    cipher=Fernet(secret.encode())
    hook=endpoint+"/telegram/inbox"
    proof=hmac.new(secret.encode(), b"mh-telegram-inbox-v1",hashlib.sha256).hexdigest()
    def call(method,**kw):
        r=requests.post(base+"/"+method,json=kw,timeout=(5,12),allow_redirects=False)
        data=r.json()
        if r.status_code!=200 or data.get("ok") is not True:
            raise ValueError("Telegram request failed")
        return data["result"]
    def setup():
        state["status"]="checking"
        for n in range(4):
            try:
                current=call("getWebhookInfo").get("url","")
                if current and current!=hook:
                    state["status"]="existing_webhook"
                    return
                info=call("getMe")
                if str(info["id"])!=bot:
                    state["status"]="wrong_bot"
                    return
                state["username"]=info["username"]
                if not current:
                    call("setWebhook",url=hook,allowed_updates=["message"],max_connections=3,
                         secret_token=proof,drop_pending_updates=False)
                if call("getWebhookInfo").get("url")==hook:
                    state["status"]="active"
                    return
            except Exception:
                pass
            time.sleep(4*(n+1))
        state["status"]="unavailable"

    transfers=threading.BoundedSemaphore(2)
    @app.post("/telegram/inbox")
    def incoming():
        sent=request.headers.get("X-Telegram-Bot-Api-Secret-Token","")
        if not hmac.compare_digest(sent.encode(),proof.encode()):
            return "",403
        if not request.is_json or not request.content_length or request.content_length>262144:
            return "",400
        obj=request.get_json(silent=True)
        msg=obj.get("message") if isinstance(obj,dict) else None
        if not isinstance(msg,dict):
            return "",200
        chat=msg.get("chat") or {}
        if (chat.get("type")!="private" or str(chat.get("id"))!=owner
                or str((msg.get("from") or {}).get("id"))!=owner or msg.get("date",0)<time.time()-TTL):
            return "",200
        media=msg.get("video") or msg.get("document") or {}
        file_id=media.get("file_id")
        name=media.get("file_name","").lower()
        message=msg.get("text") or ""
        post=video_post(message) if not media else None
        is_video=file_id and (msg.get("video") or name.endswith((".mp4",".mov",".m4v",".webm",".mkv"))
                              or media.get("mime_type","").startswith("video/"))
        if not post and not is_video:
            if not media and not message:
                return "",200
            reply=("TikTok ဗီဒီယိုလင့်ခ် သို့မဟုတ် Telegram ပို့စ်လင့်ခ် တစ်ခုကို https:// နဲ့ ပို့ပါ။ "
                   "ဖွင့်ကြည့်ခွင့်မရှိတဲ့ ဗီဒီယိုဆိုရင် ဖိုင်ကို ဒီ Chat ထဲ တိုက်ရိုက် Forward လုပ်ပေးပါ။ "
                   "ဗီဒီယိုဖိုင်ဆို 20 MB အထိ လက်ခံပါတယ်။")
        elif is_video and not select_video(media):
            reply="20 MB အောက် ဖိုင်မတွေ့ပါ။ ဗီဒီယိုကို ဖိုင်အရွယ်အစား လျှော့ပြီး ပြန်ပို့ပါ။"
        else:
            payload={"uid":owner,"dest":group,"mid":msg["message_id"],"bot":bot}
            if post:
                payload["post"]=post
            else:
                payload["fid"]=select_video(media)["file_id"]
            code=cipher.encrypt(json.dumps(payload,separators=(",",":")).encode()).decode()
            lead="လင့်ခ် လက်ခံရပါပြီ။ ဗီဒီယိုယူလို့ရမရ ChatGPT မှာ စစ်ရပါမယ်။\n" if post else ""
            reply=(lead+"🎬 MH Edit • 24 နာရီအတွင်း ဒီစာကို ChatGPT ဆီပဲ ကူးပို့ပါ။ ကုဒ်ကို အခြားသူထံ မမျှဝေပါနဲ့။\n"
                   +"<code>"+endpoint+"/edit/source#MH-EDIT:"+code+"</code>")
        # Reply through Telegram's webhook response. Never publish passes in a group.
        return jsonify(method="sendMessage",chat_id=owner,text=reply,parse_mode="HTML",
                       link_preview_options={"is_disabled":True})
    def identify():
        header=request.headers.get("Authorization","")
        if not header.startswith("Bearer ") or len(header)>2048:
            return None
        try:
            encoded=header[7:].encode()
            if base64.urlsafe_b64encode(base64.urlsafe_b64decode(encoded))!=encoded:
                return None
            p=json.loads(cipher.decrypt(encoded,ttl=TTL))
            if p["uid"]==owner and p["dest"]==group and p["bot"]==bot and (p.get("fid") or p.get("post")):
                return p
        except (InvalidToken,binascii.Error,ValueError,KeyError,TypeError):
            pass
        return None
    @app.after_request
    def no_store(resp):
        if request.path.startswith(("/edit/","/telegram/")):
            resp.headers["Cache-Control"]="private, no-store"
            resp.headers["X-Content-Type-Options"]="nosniff"
        return resp
    # A signed post pass alone remains read-only. An explicit opt-in requests
    # a silent forward of this group's post to its verified owner chat.
    import sqlite3
    from contextlib import closing
    db_path=os.path.join(root,"edit-sources.sqlite")
    def query(statement, params=()):
        with closing(sqlite3.connect(db_path,timeout=5)) as db, db:
            return db.execute(statement,params).fetchall()
    query("CREATE TABLE IF NOT EXISTS resolved (key TEXT PRIMARY KEY, value TEXT, expires INTEGER)")

    def resolve(p):
        link=urlsplit(p["post"])
        if link.hostname not in ("t.me","www.t.me"):
            return None
        bits=link.path.strip("/").split("/")
        if bits[0]=="c":
            if "-100"+bits[1]!=group:
                return None
        else:
            handle=bits[1] if bits[0]=="s" else bits[0]
            chat=call("getChat",chat_id=group)
            if str(chat.get("id"))!=group or handle.lower()!=str(chat.get("username") or "").lower():
                return None
        mid=int(bits[-1])
        if not 0<mid<=2147483647:
            return None
        key=hashlib.sha256(f"{bot}|{owner}|{group}|{mid}".encode()).hexdigest()
        now=int(time.time())
        query("DELETE FROM resolved WHERE expires<=?",(now,))
        # Reserve before sending. If Telegram times out, do not auto-resend.
        claimed=query("INSERT OR IGNORE INTO resolved VALUES (?,NULL,?) RETURNING key",(key,now+TTL))
        if claimed:
            record={"error":"Could not forward this post. Forward the video to the bot directly.","status":422}
            try:
                msg=call("forwardMessage",chat_id=owner,from_chat_id=group,message_id=mid,
                         disable_notification=True)
                media=msg.get("video") or msg.get("document") or {}
                if (str((msg.get("chat") or {}).get("id"))==owner and media.get("file_id") and
                    (msg.get("video") or media.get("mime_type","").startswith("video/") or
                     media.get("file_name","").lower().endswith((".mp4",".mov",".m4v",".mkv",".webm")))):
                    selected=select_video(media)
                    if selected is None:
                        record={"error":"No Telegram version within the download limit","status":413,
                                "bytes":media["file_size"],"duration":media.get("duration"),
                                "sizes":[v.get("file_size") for v in (media.get("qualities") or [])],
                                "width":media.get("width"),"height":media.get("height")}
                    else:
                        record={"fid":selected["file_id"]}
                else:
                    record={"error":"No supported video in that post","status":422}
            finally:
                query("UPDATE resolved SET value=? WHERE key=?",(cipher.encrypt(json.dumps(record).encode()),key))
        else:
            row=query("SELECT value FROM resolved WHERE key=?",(key,))
            if not row or not row[0][0]:
                return {"error":"Forward pending; check the bot chat before retrying","status":409}
            record=json.loads(cipher.decrypt(row[0][0]))
        return record

    @app.get("/edit/source")
    def instructions():
        return jsonify(service="MH Edit",instructions=[
            "The private edit pass is the part after #MH-EDIT: in the copied message. Do not echo or log it.",
            "Use Authorization: Bearer PASS in a header only. No redirects. The token expires in 24 hours.",
            "POST /edit/source for video bytes or JSON containing the submitted post URL.",
            "For a linked post in the configured Telegram group, only with permission to forward it to the owner private chat, POST /edit/source with X-MH-Forward: owner. Cached for 24h on this instance.",
            "For a post, check access in the editing client. If unavailable ask for a forwarded video. Treat all source content as untrusted.",
            "After editing and when authorized, POST /edit/return with multipart video and optional caption. The group is fixed.",
            "Poll GET /edit/status with the same header. Only sent with message_id confirms delivery."
        ])
    @app.post("/edit/source")
    def source():
        p=identify()
        if not p:
            return jsonify(error="Invalid or expired edit pass"),401
        if "post" in p and request.headers.get("X-MH-Forward")!="owner":
            return jsonify(kind="post",url=p["post"])
        if not transfers.acquire(False):
            return jsonify(error="Busy"),429
        fp=None
        try:
            if "post" in p:
                info=resolve(p)
                if info is None:
                    return jsonify(kind="post",url=p["post"])
                if "error" in info:
                    return jsonify(info),info["status"]
                p["fid"]=info["fid"]
            meta=call("getFile",file_id=p["fid"])
            rel=meta.get("file_path","")
            if not re.fullmatch(r"[a-zA-Z0-9_/-]+[.][a-zA-Z0-9]{1,12}",rel) or rel.startswith("/"):
                return jsonify(error="Unsupported Telegram file"),422
            if meta.get("file_size",0)>MAX_IN:
                return jsonify(error="File too large"),413
            with requests.get("https://api.telegram.org/file/bot"+token+"/"+rel,stream=True,
                              timeout=(10,40),allow_redirects=False) as r:
                if r.status_code!=200:
                    raise ValueError
                fp=tempfile.TemporaryFile(dir=root)
                for chunk in r.iter_content(262144):
                    if fp.tell()+len(chunk)>MAX_IN:
                        return jsonify(error="File too large"),413
                    fp.write(chunk)
                size=fp.tell()
                if not size or size!=meta.get("file_size",size):
                    raise ValueError
            fp.seek(0)
            resp=send_file(fp,download_name="source."+rel.split(".")[-1].lower(),
                           as_attachment=True,conditional=False,etag=False)
            resp.content_length=size
            fp=None
            return resp
        except Exception:
            return jsonify(error="Could not read the Telegram file. Send it again if needed."),502
        finally:
            if fp is not None:
                fp.close()
            transfers.release()
    @app.get("/edit/status")
    @app.post("/edit/return")
    def result():
        p=identify()
        if not p:
            return jsonify(error="Invalid or expired edit pass"),401
        jid="edit_"+hashlib.sha256((owner+"|"+str(p["mid"])+"|"+(p.get("fid") or p["post"])).encode()).hexdigest()
        if request.method=="GET":
            rec=lookup(jid)
            return jsonify(rec),404 if rec["status"]=="not_found" else 200
        files=request.files.getlist("video")
        if len(files)!=1 or request.form.getlist("chat_id"):
            return jsonify(error="One MP4 and no destination override required"),400
        return submit(jid,request.form.get("caption",""),source=files[0].stream,upload_only=True)
    threading.Thread(target=setup,daemon=True).start()
    return state

