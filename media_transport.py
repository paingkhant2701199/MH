"""Large transfers use only the bot identity, never a phone login."""
import asyncio
import logging
import os
import re
import threading
from pathlib import Path

DOWNLOAD = 20_000_000
UPLOAD = 50_000_000
MAX_BYTES = 500_000_000
EXT = (".mp4", ".mov", ".webm", ".mkv", ".m4v")


class MediaError(Exception):
    """Safe message for an authenticated client."""


class LargeFiles:
    def __init__(self, token, chat):
        self.token = token
        self.chat = chat
        self.api_id = os.getenv("TELEGRAM_API_ID", "").strip()
        self.api_hash = os.getenv("TELEGRAM_API_HASH", "").strip()
        self.enabled = bool(re.fullmatch(r"[1-9][0-9]{0,9}", self.api_id)
                            and re.fullmatch("[0-9A-Fa-f]{32}", self.api_hash)
                            and re.fullmatch("-100[0-9]+", chat))
        self.state = "starting" if self.enabled else "disabled"
        self.client = None
        self.started = threading.Event()
        if self.enabled:
            threading.Thread(target=self._serve, daemon=True, name="telegram-media").start()

    def _serve(self):
        logging.getLogger("telethon").setLevel(logging.CRITICAL)
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.guard = asyncio.Lock()
        self.slots = asyncio.Semaphore(2)
        self.started.set()
        self.loop.create_task(self._probe())
        self.loop.run_forever()

    async def _probe(self):
        for wait in (0, 30, 120):
            await asyncio.sleep(wait)
            try:
                await asyncio.wait_for(self._connect(), 55)
                return
            except Exception:
                if self.state == "starting":
                    self.state = "unavailable"

    async def _connect(self):
        from telethon import TelegramClient, utils
        from telethon.sessions import MemorySession
        async with self.guard:
            if self.client and self.client.is_connected():
                return self.client
            bot = self.client or TelegramClient(
                MemorySession(), int(self.api_id), self.api_hash, receive_updates=False,
                request_retries=2, connection_retries=2, timeout=12, flood_sleep_threshold=10)
            stage = "connect"
            try:
                await bot.connect()
                stage = "bot_login"
                me = await bot.get_me() or await bot.sign_in(bot_token=self.token)
                if not me.bot or str(me.id) != self.token.split(":")[0]:
                    raise MediaError("Bot mismatch")
                stage = "group_access"
                peer = await bot.get_input_entity(int(self.chat))
                if str(utils.get_peer_id(peer)) != self.chat:
                    raise MediaError("Group mismatch")
            except BaseException:
                self.state = stage + "_failed"
                self.client = None
                await bot.disconnect()
                raise
            self.client = bot
            self.state = "ready"
            return bot

    async def _run(self, func, args):
        async with self.slots:
            bot = await asyncio.wait_for(self._connect(), 60)
            return await func(bot, *args)

    def run(self, func, *args):
        if not self.enabled or not self.started.wait(3):
            raise MediaError("Large media is not configured")
        task = asyncio.run_coroutine_threadsafe(self._run(func, args), self.loop)
        try:
            return task.result(timeout=3600)
        except TimeoutError:
            task.cancel()
            raise MediaError("Transfer timed out") from None

    @staticmethod
    async def _read(bot, chat, mid, path, expected):
        msg = await bot.get_messages(int(chat), ids=int(mid))
        if (not msg or str(msg.chat_id) != str(chat) or msg.id != int(mid)
                or getattr(msg, "noforwards", False) or not msg.document):
            raise MediaError("Video missing or protected")
        doc = msg.document
        name = str(msg.file.name or "").lower()
        if not ((doc.mime_type or "").startswith("video/") or name.endswith(EXT)):
            raise MediaError("Not a video")
        if not 0 < doc.size <= MAX_BYTES:
            raise MediaError("Maximum source is 500 MB")
        if expected and doc.size != expected:
            raise MediaError("Video changed. Request a new Edit Key")
        with path.open("wb") as fp:
            def check(done, total):
                if done > doc.size:
                    raise MediaError("Unexpected size")
            await bot.download_media(msg, file=fp, progress_callback=check)
            if fp.tell() != doc.size:
                raise MediaError("Incomplete video")
        return Path(name).suffix if name.endswith(EXT) else ".mp4"

    def download(self, chat, mid, path, expected=0):
        if str(chat) not in (self.chat, os.environ.get("EDIT_OWNER_ID","").strip()):
            raise MediaError("Chat mismatch")
        return self.run(self._read, chat, mid, path, expected)

    @staticmethod
    async def _send(bot, destination, path, caption, before_send):
        from telethon import types, utils
        size = path.stat().st_size
        if not 0 < size <= MAX_BYTES:
            raise MediaError("Maximum upload is 500 MB")
        peer = await bot.get_input_entity(int(destination))
        if str(utils.get_peer_id(peer)) != destination:
            raise MediaError("Destination mismatch")
        meta = await asyncio.to_thread(utils._get_metadata, str(path))
        attrs = [types.DocumentAttributeFilename("Final.mp4")]
        if meta and all(meta.has(k) for k in ("width","height","duration")):
            attrs.append(types.DocumentAttributeVideo(
                duration=meta.get("duration").total_seconds(), w=meta.get("width"),
                h=meta.get("height"), supports_streaming=True))
        handle = await bot.upload_file(str(path), file_size=size, file_name="Final.mp4", part_size_kb=512)
        before_send()
        msg = await bot.send_file(peer, handle, mime_type="video/mp4", caption=caption,
                                  parse_mode=None, attributes=attrs, supports_streaming=True,
                                  nosound_video=True)
        if not msg or msg.id <= 0 or str(msg.chat_id) != destination:
            raise MediaError("No Telegram receipt")
        return msg.id

    def send(self, destination, path, caption, before_send):
        if destination != self.chat:
            raise MediaError("Large uploads require the configured group")
        return self.run(self._send, destination, path, caption, before_send)
