# Telegram သို့ Final MP4 ပို့ရန်

ဗီဒီယိုတည်းဖြတ်ပြီးသား ဖိုင်ကို လက်ခံပြီး Telegram Bot နဲ့ ပို့ပေးတဲ့ server ပါ။ ဗီဒီယိုတည်းဖြတ်ခြင်းကို ChatGPT ဘက်မှာ လုပ်ပါတယ်။ Render မှာ server တင်ပြီးရုံနဲ့ ChatGPT ထဲက ဖိုင်တွေကို အလိုအလျောက် မမြင်နိုင်ပါ။

## ၁။ ရှိပြီးသား Render service ပြင်ရန်

- လက်ရှိ Git branch နဲ့ Render settings ကို အရင်မှတ်ထားပါ။ ZIP ဖြည်ပြီး ဖိုင်တွေကို Render နဲ့ ချိတ်ထားတဲ့ repository ရဲ့ service root ထဲထည့်ပါ။ ZIP ကိုယ်တိုင်ကို တင်ရုံနဲ့ မရပါ။ အရင်ဖိုင်နာမည် main.py ဖြစ်ခဲ့ရင်လည်း Start Command မှာ app:app ကိုသုံးပါ။
- Render Dashboard → Web Service → Environment မှာ အောက်ပါအချက်တွေကို သတ်မှတ်ပါ။ ကုဒ်၊ Git၊ ChatGPT စာထဲမှာ secret တန်ဖိုးတွေ မထည့်ပါနဲ့။

| Variable | သတ်မှတ်ရန် |
| --- | --- |
| BOT_TOKEN | မူရင်း BotFather token ကို Render မှာသာထားပါ |
| DEFAULT_CHAT_ID | MH and Mg Naing Edit GP အတွက် -1005986135743 ကို တိုက်စစ်ပြီး ထည့်ပါ |
| WEBHOOK_API_KEY | Bot token နဲ့မတူတဲ့ ကျပန်း secret ကိုသုံးပါ။ Python ဖြင့် secrets.token_urlsafe(32) ထုတ်နိုင်ပါတယ်။ ရှိပြီးသား စိတ်ချရတဲ့ key ကိုလည်း ဆက်သုံးနိုင်ပါတယ်။ |
| TELEGRAM_API_BASE | ပုံမှန် Telegram အတွက် မထည့်ပါနဲ့။ ကိုယ်ပိုင် Local Bot API ရှိမှ bot token အပါအဝင် /bot… ဖြင့်ဆုံးတဲ့ URL ကို server secret အဖြစ် ထည့်ပါ။ |
| MAX_VIDEO_BYTES | ပုံမှန် 50000000 ဖြစ်ပါတယ်။ ကိုယ်ပိုင် Local Bot API သုံးမှ တိုးပါ။ Render နဲ့ client အကန့်အသတ်တွေ ရှိနိုင်ပါတယ်။ |
| ALLOWED_DOWNLOAD_HOSTS | /webhook သုံးမယ်ဆိုရင် ကိုယ်ယုံကြည်တဲ့ ဖိုင်ဆာဗာ hostname အတိအကျကို ကော်မာနဲ့ ခွဲထည့်ပါ။ URL အပြည့် မထည့်ပါနဲ့။ *.oaiusercontent.com ကို ကုဒ်က လက်ခံထားပါတယ်။ အခြား shared domains အားလုံးကို မဖွင့်ပါနဲ့။ |

Python 3.12 ဖြင့် စမ်းထားပါတယ်။ Bot ကို သတ်မှတ်ထားတဲ့ Group မှာ ဗီဒီယိုပို့ခွင့်ပေးပါ။

Build Command

    pip install -r requirements.txt

Start Command

    gunicorn -w 1 --threads 4 --timeout 300 --bind 0.0.0.0:$PORT app:app

Health Check Path ကို /health ထားပြီး deploy လုပ်ပါ။ https://time-zu35.onrender.com/health မှာ version 2 နဲ့ status ok ဟုပြရင် settings ပါပြီ။ Telegram အကောင့်၊ ပို့ခွင့်ကို မစစ်ရသေးပါ။ render.yaml က service အသစ်အတွက်သာပါ။ လက်ရှိ service ပြင်ရင် Blueprint အသစ် မလိုပါ။

## ၂။ ChatGPT က ဖိုင်လွှဲပေးနိုင်ရန်

ChatGPT web → Plugins ထဲမှာ Add custom MCP server ကို သုံးခွင့်ရှိမှ ဒီအပိုင်းကို ဆက်လုပ်ပါ။ မရှိရင် ဒီ ZIP နဲ့ပဲ ChatGPT ကို အလိုအလျောက် ချိတ်မရပါ။ ပုံမှန် REST သုံးရင် အပိုင်း ၁ နဲ့ပဲ ရပါတယ်။ openapi.yaml က REST အတွက်ပါ။ လက်ရှိ chat ထဲကို စာသားအဖြစ် ပို့လိုက်ရုံနဲ့ tool မချိတ်ပါ။

ချိတ်ခွင့်ရှိရင် သီးသန့် OAuth 2.1 provider မှာ ကိုယ့်အကောင့်ကိုသာ ခွင့်ပေးတဲ့ application တစ်ခု ဖန်တီးပါ။ ChatGPT ချိတ်ဆက်ရာမှာ ပြထားတဲ့ redirect URI ကို အတိအကျ သုံးပါ။ Authorization Code + PKCE၊ resource indicator၊ RS256 signed JWT access token နဲ့ telegram.send scope ပံ့ပိုးရပါမယ်။ Bot token၊ WEBHOOK_API_KEY ကို OAuth client secret အစား မသုံးပါနဲ့။

Render မှာ အပိုထည့်ရန်

- MCP_RESOURCE = https://time-zu35.onrender.com/mcp (ကိုယ်သုံးတဲ့ URL အတိအကျ၊ token ရဲ့ aud နဲ့တူရမယ်)
- OAUTH_ISSUER = provider ရဲ့ HTTPS issuer (iss အတိုင်း)
- OAUTH_JWKS_URL = provider ရဲ့ HTTPS signing keys URL
- OAUTH_CLIENT_ID = provider မှာ ဖန်တီးထားတဲ့ client ID (token ရဲ့ azp သို့မဟုတ် client_id)
- OAUTH_SUBJECT = ကိုယ်တစ်ဦးတည်းရဲ့ token sub

အပိုင်း ၁ က command နှစ်ခုအစား အောက်က command နှစ်ခုနဲ့ ပြန်တင်ပါ။ Flask routes တွေလည်း ဆက်သုံးနိုင်ပါတယ်။

    pip install -r requirements-mcp.txt
    uvicorn bridge:application --host 0.0.0.0 --port $PORT --workers 1

ChatGPT Plugins မှာ server URL ကို MCP_RESOURCE နဲ့တူအောင်ထည့်ပါ။ OAuth နဲ့ ချိတ်ပြီး ကိုယ့်အကောင့်ကနေ ဝင်ပါ။ send_final_video နဲ့ delivery_status ပေါ်တာကို စစ်ပါ။ ပထမဆုံး ကိုယ်ပိုင် စမ်းသပ် chat မှာ ဗီဒီယိုအတိုတစ်ခုနဲ့ စစ်ပြီးမှ သတ်မှတ်ထားတဲ့ Group ကို ပြောင်းပါ။

အသုံးပြုရန် ဥပမာ

> ဒီဗီဒီယိုကို edit ပြီးရင် final MP4 တစ်ဖိုင်ကိုပဲ MH and Mg Naing Edit GP ထဲ send_final_video နဲ့ ပို့ပါ။ ပို့တဲ့ job_id ကို delivery_status နဲ့စစ်ပြီး message_id ရမှ ပို့ပြီးလို့ပြောပါ။

File input လက်ခံနိုင်တဲ့ ChatGPT ပတ်ဝန်းကျင်ကနေ သက်တမ်းတို download_url ပါတဲ့ file object လွှဲဖို့လိုပါတယ်။ ထွက်လာတဲ့ URL ရဲ့ host က ခွင့်ပြုစာရင်းမှာ ပါရပါမယ်။ sandbox လမ်းကြောင်း မသုံးပါနဲ့။ ချိတ်ဆက်မှုနဲ့ ဖိုင်အရွယ်အစားအလိုက် ထပ်မံ အတည်ပြုချက်တောင်းနိုင်ပါတယ်။

## ၃။ REST နဲ့ စမ်းသပ်ရန် (တကယ်ပို့မယ်)

ယုံကြည်ရတဲ့ client မှာ WEBHOOK_API_KEY ကို environment မှာ ကြိုသတ်မှတ်ပါ။ ဖိုင်တစ်ခုစီအတွက် job_id အသစ်သုံးပါ။ အောက်က POST ကို run လိုက်ရင် သတ်မှတ်ထားတဲ့နေရာကို တကယ်ပို့မှာပါ။

    curl -sS -H "Authorization: Bearer $WEBHOOK_API_KEY" -F "video=@Final.mp4" -F "caption=Final" -F "job_id=final-0001" https://time-zu35.onrender.com/upload
    curl -sS -H "Authorization: Bearer $WEBHOOK_API_KEY" https://time-zu35.onrender.com/jobs/final-0001

မူရင်း /webhook က video_url ပါတဲ့ JSON လက်ခံဆဲပါ။ X-API-Key လည်း သုံးနိုင်ပါတယ်။ HTTPS တိုက်ရိုက် URL လိုပြီး redirect ကို လက်မခံပါ။ ခွင့်ပြု host မှာ user-controlled redirects မရှိအောင်ထားပါ။ chat_id ကို အခြားအဖွဲ့ဆီ ပြောင်းပို့လို့မရအောင် ပိတ်ထားပါတယ်။

- queued / downloading / sending ဆိုရင် စောင့်ပြီး GET ကိုပဲ ပြန်ခေါ်ပါ။
- sent နဲ့ message_id တွဲရမှ အောင်မြင်ပါတယ်။
- failed ဆိုရင် detail ကြည့်ပါ။ ပြင်ပြီးမှ job_id အသစ်နဲ့ ထပ်ပို့ပါ။ MCP မှာ failed ဖိုင်ကို ထပ်ပို့ချင်ရင် အရင်ဆုံး Group ထဲစစ်ပြီး ဖိုင်အသစ်အဖြစ် export ပြန်လုပ်ပါ။
- unknown သို့မဟုတ် not_found ဆိုရင် ထပ်မပို့ခင် Telegram ကို အရင်စစ်ပါ။
- ဒီဗားရှင်းက worker တစ်ခု၊ instance တစ်ခုအတွက်ပါ။ အများဆုံး ၄ ခု လက်ခံပြီး ၂ ခု တစ်ပြိုင်တည်းလုပ်ပါတယ်။ မှတ်တမ်းတွေ ၇ ရက်ထားပါတယ်။ ပုံမှန် temp storage ဖြစ်လို့ restart / redeploy ဖြစ်ရင် မပြီးသေးတဲ့အလုပ်နဲ့ မှတ်တမ်း ပျောက်နိုင်ပါတယ်။ Persistent disk သုံးရင် JOB_DIR ကို အဲဒီ disk ထဲက သီးသန့် directory သတ်မှတ်ပါ။ ပြတ်သွားတဲ့အလုပ်ကို အလိုအလျောက် ပြန်မပို့ပါ။
- Token သို့မဟုတ် link တွေ မပေါက်ကြားစေဖို့ debug request logging မဖွင့်ပါနဲ့။

## ၄။ Telegram ဆီ မပို့ဘဲ စမ်းရန်

    python test_app.py -v
    MP4_TEST_PATH=Final.mp4 python test_app.py -v
    python test_bridge.py -v

နောက်ဆုံး စမ်းသပ်ချက်အတွက် requirements-mcp.txt လိုပါတယ်။ Telegram အစစ်၊ ကိုယ့် OAuth provider နဲ့ ChatGPT အစစ်မှာ ချိတ်ဆက်နိုင်ကြောင်း စမ်းသပ်ချက်တွေက အာမမခံပါ။

[Render](https://render.com/docs/deploy-flask) · [Telegram](https://core.telegram.org/bots/api#sendvideo) · [File inputs](https://developers.openai.com/plugins/reference) · [MCP](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)
