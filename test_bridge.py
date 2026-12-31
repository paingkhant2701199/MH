import os, tempfile, unittest, asyncio
from unittest.mock import patch
tmp=tempfile.TemporaryDirectory()
os.environ.update(OAUTH_ISSUER="https://auth.example.org/",MCP_RESOURCE="https://test.example.org/mcp",
    OAUTH_JWKS_URL="https://auth.example.org/keys",OAUTH_CLIENT_ID="chat",OAUTH_SUBJECT="owner",
    BOT_TOKEN="fake",DEFAULT_CHAT_ID="-1005986135743",WEBHOOK_API_KEY="test",JOB_DIR=tmp.name)
import bridge
from starlette.testclient import TestClient
from mcp.server.auth.provider import AccessToken
class Tests(unittest.TestCase):
    def test_bridge(self):
        with TestClient(bridge.application,base_url="https://test.example.org") as c:
            self.assertEqual(c.get("/health").status_code,200)
            self.assertEqual(c.post("/mcp").status_code,401)
            self.assertEqual(c.post("/upload").status_code,401)
            headers={"Authorization":"Bearer test","Accept":"application/json, text/event-stream"}
            with patch.object(bridge.Verifier,'verify_token',return_value=AccessToken(token="test",client_id="chat",scopes=["telegram.send"])):
                res=c.post("/mcp",headers=headers,json={"jsonrpc":"2.0","method":"tools/list","id":1})
                tools=res.json()['result']['tools']
                t=next(t for t in tools if t['name']=='send_final_video')
                self.assertEqual(t['_meta']['openai/fileParams'],['video'])
                self.assertEqual(sorted(t['inputSchema']['$defs']['Video']['required']),['download_url','file_id'])
                self.assertEqual(len(t['inputSchema']['$defs']['Video']['properties']),4)
                print("MCP file input schema OK")
if __name__=="__main__":unittest.main()
