"""Send a signed text notification, without putting the webhook in logs or following redirects."""
import base64
import hmac
import json
import re
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


def valid_webhook(url):
    return bool(re.fullmatch(r"https://open\.feishu\.cn/open-apis/bot/v2/hook/[A-Za-z0-9-]+", url))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def send_text(url, secret, text, *, mock=False):
    parts = urlsplit(url)
    local = mock and parts.scheme == "http" and parts.hostname == "127.0.0.1"
    if not (local or valid_webhook(url)) or not secret:
        raise ValueError("Unexpected Feishu recipient or empty signing key.")
    timestamp = str(int(time.time()))
    signature = base64.b64encode(hmac.digest((timestamp + "\n" + secret).encode(), b"", "sha256")).decode()
    data = json.dumps({"timestamp": timestamp, "sign": signature, "msg_type": "text", "content": {"text": text}},
                      ensure_ascii=False).encode()
    opener = build_opener(ProxyHandler({}), NoRedirect()) if local else build_opener(NoRedirect())
    req = Request(url, data=data, headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with opener.open(req, timeout=6) as response:
            reply = json.loads(response.read(16384))
    except HTTPError as error:
        return {"state": "http_error", "http_status": error.code}
    except (OSError, ValueError):
        return {"state": "unknown"}
    code = reply.get("code", reply.get("StatusCode")) if isinstance(reply, dict) else None
    if type(code) is not int:
        return {"state": "unknown"}
    return {"state": "accepted" if code == 0 else "rejected", "provider_code": code}
