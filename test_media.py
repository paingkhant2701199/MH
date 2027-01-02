"""Offline tests. Run separately from the cloud-only suites in a new Python process."""
import asyncio
import hashlib
import io
import os
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch, MagicMock
from media_transport import MAX_BYTES, LargeFiles, MediaError
from transfer_parts import PART
from telethon import types

os.environ.update(TELEGRAM_API_ID="123456",TELEGRAM_API_HASH="0"*32)
with patch.object(LargeFiles,"_serve"):
    from test_inbox import c, feed, secret, svc, response

svc.media.state="ready"
sample=b"0000ftypisom"+b"z"*100


def auth(reply):
    assert reply.json["chat_id"]=="12345"
    return {"Authorization":"Bearer "+reply.json["text"].split("MH-EDIT:")[1].split("<")[0]}


def group(mid=1000,owner=12345,target=-1002345,size=MAX_BYTES,cmd="/edit စမ်းသပ်ချက်",protected=False):
    chat=dict(id=target,type="supergroup")
    item=dict(message_id=89,chat=chat,video=dict(file_id="asset",file_size=size),
              has_protected_content=protected)
    msg=dict(chat=chat,message_id=mid,date=int(time.time()),text=cmd,reply_to_message=item)
    msg["from"]={"id":owner}
    return c.post("/telegram/inbox",json={"message":msg},
                  headers={"X-Telegram-Bot-Api-Secret-Token":secret})


class Tests(unittest.TestCase):
    def test_owner(self):
        self.assertFalse(group(owner=100).data)
        self.assertFalse(group(target=-1004567).data)
        self.assertFalse(group(cmd="/edit@other").data)
        self.assertFalse(group(cmd="/upload").data)
        self.assertNotIn("MH-EDIT:",group(protected=True).json["text"])
        self.assertNotIn("MH-EDIT:",group(size=MAX_BYTES+1).json["text"])
        self.assertIn("MH-EDIT:",group(cmd="/edit@test").json["text"])
        self.assertFalse(feed(uid=67890,text="/upload").data)
        self.assertEqual(c.get("/edit/info").status_code,401)
        self.assertEqual(c.post("/edit/chunk").status_code,401)
        self.assertEqual(c.get("/edit/file").status_code,401)

    def test_menu(self):
        buttons=feed(text="/start").json["reply_markup"]
        self.assertTrue(buttons["is_persistent"])
        self.assertEqual(len(buttons["keyboard"]),2)
        key=auth(feed(text=buttons["keyboard"][0][1]["text"]))
        self.assertEqual(c.get("/edit/info",headers=key).json["scope"],"upload")
        self.assertEqual(c.post("/edit/source",headers=key).status_code,403)
        self.assertEqual(c.post("/upload",headers=key).status_code,401)
        self.assertIn("500 MB",feed(text="/status").json["text"])
        with patch("time.time",return_value=time.time()+86403):
            self.assertEqual(c.get("/edit/info",headers=key).status_code,401)

    def test_group(self):
        key=auth(group(1010))
        self.assertEqual(c.get("/edit/info",headers=key).json["caption"],"စမ်းသပ်ချက်")
        sent=response(dict(chat=dict(id=-1002345),message_id=84))
        with patch("requests.post",return_value=sent) as post:
            for _ in range(2):
                res=c.post("/edit/return",headers=key,data={"video":(io.BytesIO(sample),"f.mp4")})
                self.assertIn(res.status_code,(200,202))
            self.wait(key)
            self.assertEqual(post.call_count,1)
            fields=post.call_args.kwargs["data"].fields
            self.assertEqual(fields["chat_id"],"-1002345")
            self.assertEqual(fields["caption"],"စမ်းသပ်ချက်")

    def wait(self,key):
        for _ in range(500):
            rec=c.get("/edit/status",headers=key).json
            if rec["status"] not in ("sending","queued"):
                self.assertEqual(rec["status"],"sent")
                self.assertEqual(rec["message_id"],84)
                return
            time.sleep(.02)
        self.fail("wait timeout")

    def test_source(self):
        def download(chat,mid,path,expected):
            self.assertEqual((chat,mid),("-1002345",89))
            path.write_bytes(sample)
            return ".mp4"
        with patch.object(svc.media,"download",side_effect=download) as helper:
            for key in (auth(group(1011)),auth(feed(text="https://t.me/c/2345/89"))):
                key["X-MH-Forward"]="owner"
                self.assertEqual(c.post("/edit/source",headers=key).status_code,202)
                for _ in range(100):
                    with c.get("/edit/file",headers={**key,"Range":"bytes=4-7"}) as result:
                        if result.status_code==202:
                            time.sleep(.01)
                            continue
                        self.assertEqual(result.status_code,206)
                        self.assertEqual(result.data,b"ftyp")
                        break
                else:
                    self.fail("source timeout")
            self.assertEqual(helper.call_count,2)

    def test_size_and_peer(self):
        bot=MagicMock()
        bot.get_messages=AsyncMock(return_value=SimpleNamespace(chat_id=-1002345,id=1,
            file=SimpleNamespace(name="a.mp4"),document=SimpleNamespace(size=MAX_BYTES+1,mime_type="video/mp4")))
        with self.assertRaises(MediaError):
            asyncio.run(LargeFiles._read(bot,"-1002345",1,svc.ROOT/"x",0))
        with self.assertRaises(MediaError):
            svc.media.download("-1003000",1,svc.ROOT/"x")
        bot.download_media.assert_not_called()

    def test_caption_and_video(self):
        bot=MagicMock()
        bot.get_input_entity=AsyncMock(return_value=types.InputPeerChannel(2345,0))
        bot.upload_file=AsyncMock(return_value=types.InputFileBig(1,2,"Final.mp4"))
        bot.send_file=AsyncMock(return_value=SimpleNamespace(id=42,chat_id=-1000000002345))
        path=svc.ROOT/"test.part"
        path.write_bytes(sample)
        with patch("telethon.utils._get_metadata",return_value=None):
            self.assertEqual(asyncio.run(LargeFiles._send(bot,"-1000000002345",path,"A&B",lambda:None)),42)
        self.assertEqual(bot.send_file.call_args.kwargs["caption"],"A&B")
        self.assertTrue(bot.send_file.call_args.kwargs["supports_streaming"])

    def test_chunked(self):
        key=auth(group(1012))
        data=b"x"*PART
        limit=MAX_BYTES if os.getenv("TEST_500")=="1" else 50_000_001
        digest=hashlib.sha256()
        offset=0
        def put(position,block):
            return c.post("/edit/chunk",data=block,content_type="application/octet-stream",
                          headers={**key,"Upload-Offset":str(position)})
        self.assertEqual(put(5,sample).status_code,409)
        self.assertEqual(put(MAX_BYTES,b"1").status_code,413)
        while offset<limit:
            part=data[:min(PART,limit-offset)]
            if offset==0:
                part=sample+part[len(sample):]
            self.assertEqual(c.get("/edit/chunk",headers=key).json["offset"],offset)
            res=put(offset,part)
            self.assertEqual(res.status_code,200)
            digest.update(part)
            offset+=len(part)
            self.assertEqual(offset,res.json["offset"])
        form=dict(size=limit,sha256="bad",caption="ပုံစံအသစ်")
        self.assertEqual(c.post("/edit/return",headers=key,json=form).status_code,409)
        form["sha256"]=digest.hexdigest()
        def transfer(dest,path,caption,start):
            self.assertEqual((dest,path.stat().st_size,caption),("-1002345",limit,"ပုံစံအသစ်"))
            with path.open("rb") as fp:
                self.assertEqual(hashlib.file_digest(fp,"sha256").hexdigest(),digest.hexdigest())
            start()
            return 84
        with patch.object(svc.media,"send",side_effect=transfer) as sent:
            self.assertEqual(c.post("/edit/return",headers=key,json=form).status_code,202)
            self.wait(key)
            self.assertEqual(sent.call_count,1)
            self.assertEqual(put(0,sample).status_code,409)
        print("Verified upload",offset)

    @unittest.skipUnless(os.getenv("TEST_500")=="1","full-size fixture")
    def test_full_download(self):
        bot=MagicMock()
        bot.get_messages=AsyncMock(return_value=SimpleNamespace(chat_id=-1002345,id=88,
            file=SimpleNamespace(name="a.mp4"),document=SimpleNamespace(size=MAX_BYTES,mime_type="video/mp4")))
        async def fake(msg,file,progress_callback):
            chunk=b"x"*524288
            while file.tell()<MAX_BYTES:
                file.write(chunk[:MAX_BYTES-file.tell()])
                progress_callback(file.tell(),MAX_BYTES)
        bot.download_media=fake
        path=svc.ROOT/"download.bin"
        asyncio.run(LargeFiles._read(bot,"-1002345",88,path,MAX_BYTES))
        self.assertEqual(path.stat().st_size,MAX_BYTES)
        print("Verified source",path.stat().st_size)
        path.unlink()


if __name__=="__main__":
    unittest.main()
