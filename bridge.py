"""Optional authenticated MCP endpoint on the same host as Flask."""
import os, asyncio, hashlib
from urllib.parse import urlsplit
import jwt
from typing_extensions import TypedDict, NotRequired
from mcp.server.fastmcp import FastMCP
from mcp.server.auth.settings import AuthSettings
from mcp.server.auth.provider import AccessToken
from mcp.types import ToolAnnotations
from a2wsgi import WSGIMiddleware
from starlette.routing import Mount
import app

ISS=os.environ["OAUTH_ISSUER"]
RESOURCE=os.environ["MCP_RESOURCE"].rstrip("/")
JWKS=os.environ["OAUTH_JWKS_URL"]
SUB=os.environ["OAUTH_SUBJECT"]
CLIENT=os.environ["OAUTH_CLIENT_ID"]
SCOPE="telegram.send"
if not all(urlsplit(u).scheme=="https" and urlsplit(u).hostname for u in (ISS,RESOURCE,JWKS)) or not RESOURCE.endswith("/mcp") or not SUB or not CLIENT or not app.ready():
    raise RuntimeError("Check OAuth, destination and bot settings")
keys=jwt.PyJWKClient(JWKS,timeout=6)

class Verifier:
    async def verify_token(self,token):
        try:
            key=await asyncio.to_thread(keys.get_signing_key_from_jwt,token)
            c=jwt.decode(token,key.key,algorithms=["RS256"],audience=RESOURCE,issuer=ISS,
                         options={"require":["exp","sub","iss","aud"]})
            scopes=c.get("scope","").split()
            if c["sub"]!=SUB or (c.get("azp") or c.get("client_id"))!=CLIENT or SCOPE not in scopes:
                return None
            return AccessToken(token=token,client_id=CLIENT,subject=SUB,scopes=scopes,expires_at=c["exp"],resource=RESOURCE)
        except Exception:
            return None

server=FastMCP("Telegram Final Video",host="0.0.0.0",stateless_http=True,json_response=True,
    auth=AuthSettings(issuer_url=ISS,resource_server_url=RESOURCE,required_scopes=[SCOPE]),
    token_verifier=Verifier())

class Video(TypedDict):
    file_id:str
    download_url:str
    mime_type:NotRequired[str]
    file_name:NotRequired[str]

@server.tool(meta={"openai/fileParams":["video"]},
    annotations=ToolAnnotations(readOnlyHint=False,destructiveHint=False,openWorldHint=True,idempotentHint=False))
def send_final_video(video:Video,caption:str="")->dict:
    """Send one approved final MP4 to the configured Telegram group. Use the file input, never a pasted link. Check delivery_status after queueing. Never retry unknown deliveries automatically."""
    if not video["file_id"]:
        return {"error":"Missing file ID"}
    jid=hashlib.sha256((app.CHAT+"|"+video["file_id"]).encode()).hexdigest()
    return app.submit(jid,caption,video["download_url"])[0]

@server.tool(annotations=ToolAnnotations(readOnlyHint=True,openWorldHint=False))
def delivery_status(job_id:str)->dict:
    """Read the status of one Telegram job. Only sent with a message ID confirms delivery."""
    return app.fetch(job_id)

application=server.streamable_http_app()
application.routes.append(Mount("/",app=WSGIMiddleware(app.app)))
