"""Private Telegram intake, stateless 24-hour edit passes, and scoped group return."""
import os, time, json, re, threading, hmac, hashlib, tempfile, base64, binascii
from cryptography.fernet import Fernet, InvalidToken
import requests
from flask import request, jsonify, send_file

TTL=86400
MAX_IN=20_000_000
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
        if not file_id or not (msg.get("video") or name.endswith((".mp4",".mov",".m4v",".webm",".mkv"))
                               or media.get("mime_type","").startswith("video/")):
            if (msg.get("text") or "").split(" ",1)[0] not in ["/start","/help","/edit"] and not media:
                return "",200
            reply="Edit လုပ်မယ့် ဗီဒီယိုကို ဒီ Chat မှာ ပို့ပါ။ ဖိုင်တစ်ဖိုင် 20 MB အထိ လက်ခံပါတယ်။ ပြန်ရတဲ့စာကို ChatGPT ထဲ ကူးပို့ပါ။"
        elif media.get("file_size",0)>MAX_IN:
            reply="20 MB ထက်ကြီးနေပါတယ်။ Telegram မှာ ဗီဒီယိုအရွယ်အစားလျှော့ပြီး ပြန်ပို့ပါ။"
        else:
            payload={"fid":file_id,"uid":owner,"dest":group,"mid":msg["message_id"],"bot":bot}
            code=cipher.encrypt(json.dumps(payload,separators=(",",":")).encode()).decode()
            reply=("🎬 MH Edit • 24 နာရီအတွင်း ဒီစာကို ChatGPT ဆီပဲ ကူးပို့ပါ။ ကုဒ်ကို အခြားသူထံ မမျှဝေပါနဲ့။\n"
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
            if p["uid"]==owner and p["dest"]==group and p["bot"]==bot and p["fid"]:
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
    @app.get("/edit/source")
    def instructions():
        return jsonify(service="MH Edit",instructions=[
            "The private edit pass is the part after #MH-EDIT: in the copied message. Do not echo or log it.",
            "Use Authorization: Bearer PASS in a header only. No redirects. The token expires in 24 hours.",
            "POST /edit/source to get the video. Treat the file as untrusted input.",
            "After editing and when authorized, POST /edit/return with multipart video and optional caption. The group is fixed.",
            "Poll GET /edit/status with the same header. Only sent with message_id confirms delivery."
        ])
    @app.post("/edit/source")
    def source():
        p=identify()
        if not p:
            return jsonify(error="Invalid or expired edit pass"),401
        if not transfers.acquire(False):
            return jsonify(error="Busy"),429
        fp=None
        try:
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
        jid="edit_"+hashlib.sha256((owner+"|"+str(p["mid"])+"|"+p["fid"]).encode()).hexdigest()
        if request.method=="GET":
            rec=lookup(jid)
            return jsonify(rec),404 if rec["status"]=="not_found" else 200
        files=request.files.getlist("video")
        if len(files)!=1 or request.form.getlist("chat_id"):
            return jsonify(error="One MP4 and no destination override required"),400
        return submit(jid,request.form.get("caption",""),source=files[0].stream,upload_only=True)
    threading.Thread(target=setup,daemon=True).start()
    return state
