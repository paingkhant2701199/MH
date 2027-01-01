import os,time,unittest,io,tempfile,hmac,hashlib,importlib
from unittest.mock import patch,MagicMock
from cryptography.fernet import Fernet
temp=tempfile.TemporaryDirectory()
os.environ.update(BOT_TOKEN="101:test",WEBHOOK_API_KEY="testkey",DEFAULT_CHAT_ID="999",VIDEO_UPLOAD_CHAT_ID="-1002345",VIDEO_UPLOAD_KEY_SHA256=hashlib.sha256(b"a"*40).hexdigest(),EDIT_OWNER_ID="12345",EDIT_PASS_KEY=Fernet.generate_key().decode(),EDIT_ORIGIN="https://example.onrender.com",EDIT_BOT_ID="101",JOB_DIR=temp.name)
secret=hmac.new(os.environ['EDIT_PASS_KEY'].encode(),b'mh-telegram-inbox-v1',hashlib.sha256).hexdigest()
def response(obj):
    r=MagicMock(status_code=200)
    r.json.return_value={"ok":True,"result":obj}
    return r
with patch("requests.post",side_effect=[response({"url":""}),response({"id":101,"username":"test"}),response(True),response({"url":"https://example.onrender.com/telegram/inbox"})]) as setup:
    import app as svc
    for i in range(100):
        if svc.inbox.get('status')=='active':break
        time.sleep(.01)
    assert setup.call_count==4 and setup.call_args_list[2].kwargs["json"]["secret_token"]==secret
c=svc.app.test_client()
def feed(uid=12345,kind="private",size=1024,key=secret,doc=False,text=None):
    media={"file_id":"mock-id","file_size":size,"file_name":"mock.mp4"}
    m={"chat":{"id":uid,"type":kind},"from":{"id":uid},"message_id":123,"date":int(time.time()),"document" if doc else "video":media}
    if text is not None:
        del m['video']
        m['text']=text
    return c.post('/telegram/inbox',json={"message":m},headers={"X-Telegram-Bot-Api-Secret-Token":key})
def auth():
    r=feed()
    assert r.json["chat_id"]=="12345" and r.json['method']=='sendMessage'
    return {"Authorization":"Bearer "+r.json['text'].split('MH-EDIT:')[1].split('<')[0]}
class Test(unittest.TestCase):
    def get_post(self, path, consent=True):
        code=feed(text="https://t.me/"+path).json["text"].split("MH-EDIT:")[1].split("<")[0]
        headers={"Authorization":"Bearer "+code}
        if consent:
            headers["X-MH-Forward"]="owner"
        return c.post("/edit/source",headers=headers)
    def test_link_source(self):
        chat=response({"id":-1002345,"username":"Example"})
        source=response({"chat":{"id":12345},"video":{"file_id":"mocksource","file_size":6}})
        file=response({"file_path":"videos/file_4.mp4","file_size":6})
        with patch("requests.post",side_effect=[chat,source,file,file]) as api,patch("requests.get") as download:
            v=download.return_value.__enter__.return_value
            v.status_code=200; v.iter_content.return_value=[b"abcxyz"]
            self.assertEqual(self.get_post("example/51",False).json["kind"],"post")
            api.assert_not_called()
            for path in ["example/51","c/2345/51"]:
                with self.get_post(path) as res:
                    self.assertEqual(res.data,b"abcxyz")
            self.assertEqual([x.args[0].split("/")[-1] for x in api.call_args_list],
                             ["getChat","forwardMessage","getFile","getFile"])
            self.assertEqual(api.call_args_list[1].kwargs["json"],
                             dict(chat_id="12345",from_chat_id="-1002345",message_id=51,disable_notification=True))
    def test_video_selection(self):
        from inbox import select_video
        media={"file_id":"full","file_size":65000000,"qualities":[
            {"file_id":"large","file_size":21000000,"width":1080,"height":1920},
            {"file_id":"medium","file_size":19000000,"width":720,"height":1280},
            {"file_id":"small","file_size":9000000,"width":480,"height":854},
            {"file_id":"unknown","width":1080,"height":1920}]}
        self.assertEqual(select_video(media)["file_id"],"medium")
        self.assertIsNone(select_video(dict(media,qualities=[])))
        self.assertEqual(select_video(dict(media,file_size=20000000))["file_id"],"full")
        with patch("requests.post",side_effect=[response({"chat":{"id":12345},"video":media}),
                 response({"file_path":"videos/video.mp4","file_size":6})]) as api,patch("requests.get") as download:
            v=download.return_value.__enter__.return_value
            v.status_code=200;v.iter_content.return_value=[b"abcxyz"]
            with self.get_post("c/2345/70") as res:
                self.assertEqual(res.data,b"abcxyz")
            self.assertEqual(api.call_args.kwargs["json"],{"file_id":"medium"})
    def test_group_scope(self):
        with patch("requests.post",return_value=response({"id":-1002345,"username":"Example"})) as api:
            for path in ["othergroup/50","c/23450/51"]:
                self.assertEqual(self.get_post(path).json["kind"],"post")
            self.assertEqual(api.call_count,1)
            self.assertTrue(api.call_args.args[0].endswith("/getChat"))
    def test_forward_errors(self):
        with patch("requests.post",side_effect=[response({"chat":{"id":12345},"video":{"file_id":"abc","file_size":20000001}}),response({"text":"not video"}),TimeoutError()]) as api:
            for mid,status in [(52,413),(53,422),(54,502),(54,422)]:
                self.assertEqual(self.get_post("c/2345/"+str(mid)).status_code,status)
            self.assertEqual(api.call_count,3)
    def test_post_pass(self):
        for text,expected in [
           ("https://vt.tiktok.com/YSJafqBY5N/","https://vt.tiktok.com/YSJafqBY5N/"),
           ("edit https://www.tiktok.com/@mm.digital.shop/video/7724621314304052501?_r=1","https://www.tiktok.com/@mm.digital.shop/video/7724621314304052501"),
           ("https://t.me/c/5986135743/50","https://t.me/c/5986135743/50"),
           ("https://t.me/publicsample/23","https://t.me/publicsample/23")]:
            with patch("requests.get") as get,patch("requests.post") as post:
                r=feed(text=text)
                self.assertIn("MH-EDIT:",r.json["text"])
                self.assertNotIn(expected,r.json["text"])
                code=r.json["text"].split('MH-EDIT:')[1].split('<')[0]
                h={"Authorization":"Bearer "+code}
                self.assertEqual(c.post("/edit/source",headers=h).json,{"kind":"post","url":expected})
                self.assertEqual(c.get("/edit/status",headers=h).status_code,404)
                get.assert_not_called()
                post.assert_not_called()
        with patch.object(svc.pool,'submit') as q:
            res=c.post('/edit/return',headers=h,data={'video':(io.BytesIO(b'1234ftyp'+b'x'*32),'a.mp4')})
            self.assertEqual(res.status_code,202)
            self.assertEqual(q.call_args.args[-1],'-1002345')
    def test_invalid_posts(self):
        for bad in ["https://t.me/+invite","https://vt.tiktok.com.attacker.test/abcd",
                    "http://vt.tiktok.com/example","https://t.me@invalid.example/name/1",
                    "https://t.me/test/1 https://t.me/test/2","https://www.tiktok.com/@profile",
                    "https://t.me/bot?start=1","/start"]:
            self.assertNotIn("MH-EDIT:",feed(text=bad).json["text"])
        self.assertEqual(feed(uid=23456,text="https://t.me/test/2").data,b'')
    def test_authorization(self):
        self.assertEqual(feed(key='bad').status_code,403)
        self.assertEqual(feed(uid=23456).data,b'')
        self.assertEqual(feed(kind="group").data,b'')
        self.assertNotIn('MH-EDIT:',feed(size=20000001).json['text'])
        self.assertIn('MH-EDIT:',feed(doc=True).json['text'])
        h=auth()
        for route in ['/edit/source','/edit/return']:
            self.assertEqual(c.post(route,headers={"Authorization":h['Authorization']+"xx"}).status_code,401)
            self.assertEqual(c.post(route,headers={'X-API-Key':'testkey'}).status_code,401)
        with patch('time.time',return_value=time.time()+86460):
            self.assertEqual(c.post('/edit/source',headers=h).status_code,401)
        self.assertEqual(c.post('/upload',headers=h).status_code,401)
    def test_fetch(self):
        with patch('requests.post',return_value=response({'file_path':'videos/file_4.mp4','file_size':6})),patch('requests.get') as download:
            v=download.return_value.__enter__.return_value
            v.status_code=200;v.iter_content.return_value=[b"abc",b"xyz"]
            res=c.post('/edit/source',headers=auth())
            self.assertEqual(res.data,b'abcxyz')
            self.assertIn('no-store',res.headers['Cache-Control'])
            res.close()
            v.iter_content.return_value=[b'short']
            self.assertEqual(c.post('/edit/source',headers=auth()).status_code,502)
    def test_return(self):
        h=auth()
        self.assertEqual(c.get('/edit/status',headers=h).status_code,404)
        self.assertEqual(c.post('/edit/return',data={'chat_id':'xx'},headers=h).status_code,400)
        with patch.object(svc.pool,'submit') as q:
            for status in (202,200):
                a=c.post('/edit/return',headers=h,data={'video':(io.BytesIO(b'1234ftyp'+b'x'*32),'a.mp4')})
                self.assertEqual(a.status_code,status)
            self.assertEqual(q.call_count,1)
            self.assertEqual(q.call_args.args[-1],'-1002345')
            self.assertEqual(c.get('/edit/status',headers=h).json['status'],'queued')
    def test_old(self):
        self.assertEqual(c.get('/health').json['inbox']['status'],'active')
        self.assertEqual(c.post('/upload').status_code,401)
        self.assertEqual(c.post('/webhook',headers={'X-API-Key':'testkey'},json={'video_url':'http://example.com'}).status_code,400)
        self.assertEqual(c.get('/jobs/mockjob01',headers={'X-API-Key':'a'*40}).status_code,404)
    def test_other_webhook(self):
        with patch('requests.post',return_value=response({'url':'https://other.example/webhook'})) as conn:
            import flask,inbox
            state=inbox.install(flask.Flask('test2'),svc.BASE,svc.TOKEN,svc.UPLOAD_CHAT,svc.ready,svc.submit,svc.fetch,svc.ROOT)
            for i in range(60):
                if state['status']=='existing_webhook':break
                time.sleep(.01)
            self.assertEqual(state['status'],'existing_webhook')
            self.assertEqual(conn.call_count,1)
if __name__=='__main__': unittest.main()

