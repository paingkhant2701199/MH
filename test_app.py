"""No live Telegram calls. Optional MP4_TEST_PATH exercises a full-size file."""
import os, io, time, unittest, tempfile, hashlib
from pathlib import Path
from unittest.mock import patch, Mock

tmp=tempfile.TemporaryDirectory()
os.environ.update(BOT_TOKEN="fake",DEFAULT_CHAT_ID="-1005986135743",WEBHOOK_API_KEY="TEST_KEY",
                  JOB_DIR=tmp.name,TELEGRAM_API_BASE="https://telegram.invalid/botfake")
import app
auth={"Authorization":"Bearer TEST_KEY"}
sample=b"\x00\x00\x00\x18ftypisom"+b"a"*80

class Tests(unittest.TestCase):
    def setUp(self):
        self.client=app.app.test_client()
    def upload(self,jid,f,**extra):
        r=self.client.post("/upload",headers=auth,data=dict(job_id=jid,video=(f,"test.mp4"),**extra))
        r.request.environ["wsgi.input"].close()
        r.request.close()
        return r
    def wait(self,jid):
        for _ in range(500):
            r=self.client.get("/jobs/"+jid,headers=auth).json
            if r["status"] not in ("sending","queued","downloading"):return r
            time.sleep(.02)
        self.fail("job timeout")
    def test_guard(self):
        self.assertEqual(self.client.get('/health').status_code,200)
        self.assertEqual(self.client.post('/upload').status_code,401)
        self.assertEqual(self.client.get('/jobs/abc').status_code,401)
        self.assertEqual(self.upload("bad_dest",io.BytesIO(sample),chat_id="999").status_code,403)
        with patch.object(app,"KEY",""):
            self.assertEqual(self.client.post('/webhook',headers=auth).status_code,503)
    def test_fail(self):
        self.assertEqual(self.upload("fakevideo",io.BytesIO(b"not a video")).status_code,400)
        with patch.object(app,"LIMIT",80):
            self.assertEqual(self.upload("toolarge1",io.BytesIO(sample)).status_code,413)
        for u in ("http://localhost","https://127.0.0.1","https://files.oaiusercontent.com@bad.invalid","https://bad.invalid"):
            self.assertEqual(self.client.post('/webhook',json={'video_url':u},headers=auth).status_code,400)
    def test_full(self):
        path=os.getenv('MP4_TEST_PATH')
        data=Path(path).read_bytes() if path else sample
        def tg(url,data=None,**kw):
            self.assertTrue(url.endswith('/sendVideo'))
            self.assertEqual(data.fields['chat_id'],app.CHAT)
            self.assertIn(original,data.to_string())
            return Mock(status_code=200,json=lambda:{"ok":True,"result":{"chat":{"id":int(app.CHAT)},"message_id":712}})
        original=data
        with patch.object(app.requests,"post",side_effect=tg) as mock:
            self.assertEqual(self.upload("wedding1",io.BytesIO(data)).status_code,202)
            info=self.wait("wedding1")
            self.assertEqual(info["status"],"sent")
            self.assertEqual(info["message_id"],712)
            self.assertEqual(self.upload("wedding1",io.BytesIO(data)).json['status'],'sent')
            self.assertEqual(mock.call_count,1)
            print("MP4 bytes verified",len(data))
    def test_timeout(self):
        with patch.object(app.requests,"post",side_effect=TimeoutError()) as mock:
            self.upload("timedout",io.BytesIO(sample))
            self.assertEqual(self.wait("timedout")["status"],"unknown")
            self.assertEqual(mock.call_count,1)
    def test_reference(self):
        with patch.object(app,'download',side_effect=lambda url,path:path.write_bytes(sample)),patch.object(app.requests,"post",return_value=Mock(status_code=403,json=lambda:{"ok":False})):
            for i,body in enumerate([dict(video_url="https://files.oaiusercontent.com/a"),dict(openaiFileIdRefs=[dict(download_link="https://files.oaiusercontent.com/b")])]):
                res=self.client.post('/webhook',json=body,headers=auth)
                self.assertEqual(res.status_code,202)
                self.assertEqual(self.wait(res.json['job_id'])["status"],"failed")

if __name__=="__main__": unittest.main()
