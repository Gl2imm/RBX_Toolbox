"""OpenAI GPT Image client for AI Texture Fill (stdlib only, no bpy).

Runs inside a worker thread for the image call, so nothing here may touch bpy.
"""
import base64
import json
import os
import urllib.error
import urllib.request
import uuid

# gpt-image-2.5-sunburst: OpenAI's "most capable model for image generation and editing",
# aimed at precise edits. Same per-token price as gpt-image-2 (which OpenAI marks deprecated).
MODEL = "gpt-image-2.5-sunburst"
MODEL_LABEL = "GPT Image 2.5"
API = "https://api.openai.com/v1"
KEYS_URL = "https://platform.openai.com/api-keys"
BILLING_URL = "https://platform.openai.com/settings/organization/billing/overview"
VERIFY_URL = "https://platform.openai.com/settings/organization/general"

# USD per 1M tokens for gpt-image-2.5-sunburst (OpenAI pricing page, checked 30 Nov 2026;
# identical for gpt-image-2, 2.5 and 2.6).
PRICES = {"text_in": 5.00, "image_in": 8.00, "image_out": 30.00}
PRICES_DATE = "30 Nov 2026"
UA = "RBX-Toolbox-AI-Texture-Fill"


class ApiError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def mask_key(key):
    key = (key or "").strip()
    return f"{key[:5]}...{key[-4:]}" if len(key) > 12 else "***"


def _explain(status, body):
    """Turn an OpenAI error response into something a user can act on."""
    msg, code = "", ""
    try:
        err = json.loads(body).get("error") or {}
        msg, code = err.get("message") or "", err.get("code") or err.get("type") or ""
    except Exception:
        msg = body[:300]
    low = (msg + " " + str(code)).lower()
    if status == 401:
        return "OpenAI rejected the API key (401). Unlink it and paste a valid key."
    if "verif" in low:
        return ("Your OpenAI organization must be verified to use GPT Image models. "
                "Open Settings > Organization > General on platform.openai.com and verify, then retry.")
    if "insufficient_quota" in low or "billing" in low or "quota" in low:
        return "Your OpenAI account has no API credits left. Add credits under Billing on platform.openai.com."
    if status == 429:
        return "OpenAI rate limit reached. Wait a minute and try again."
    if "safety" in low or "moderation" in low:
        return "OpenAI's safety system rejected this image. Try a different area or hint."
    return f"OpenAI error {status}: {msg or code or 'unknown error'}"


def _send(req, timeout):
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise ApiError(_explain(e.code, body), e.code) from None
    except urllib.error.URLError as e:
        raise ApiError(f"Could not reach OpenAI: {e.reason}") from None


def _json_request(method, path, key, payload=None, timeout=60):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(f"{API}{path}", data=data, method=method, headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": UA})
    return _send(req, timeout)


def _multipart_request(path, key, fields, files, timeout):
    boundary = uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    for name, filename, content in files:
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                     f'Content-Type: image/png\r\n\r\n'.encode() + content + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    req = urllib.request.Request(f"{API}{path}", data=b"".join(parts), method="POST", headers={
        "Authorization": f"Bearer {key}", "Content-Type": f"multipart/form-data; boundary={boundary}",
        "User-Agent": UA})
    return _send(req, timeout)


def check_key(key):
    """Validate a key. Returns {"account": name or None, "has_model": bool}."""
    models = _json_request("GET", "/models", key, timeout=20)
    ids = {m.get("id", "") for m in models.get("data", [])}
    has_model = any(i == MODEL or i.startswith(MODEL + "-") for i in ids)
    account = None
    try:
        me = _json_request("GET", "/me", key, timeout=10)
        account = me.get("name") or me.get("email")
    except Exception:
        pass
    return {"account": account, "has_model": has_model}


def edit_image(key, image_png, mask_png, prompt, size, quality="medium", timeout=420):
    """Inpaint `image_png` where `mask_png` is transparent. Returns (png bytes, usage dict)."""
    W, H = size
    payload = {
        "model": MODEL, "prompt": prompt, "n": 1, "size": f"{W}x{H}", "quality": quality,
        "output_format": "png",
        "images": [{"image_url": "data:image/png;base64," + base64.b64encode(image_png).decode()}],
        "mask": {"image_url": "data:image/png;base64," + base64.b64encode(mask_png).decode()},
    }
    try:
        resp = _json_request("POST", "/images/edits", key, payload, timeout)
    except ApiError as e:
        # if the JSON form is refused, retry as a multipart upload (the form OpenAI's curl examples use)
        low = str(e).lower()
        if e.status not in (400, 415) or any(w in low for w in ("verif", "safety", "quota", "credits", "key")):
            raise
        resp = _multipart_request("/images/edits", key, {
            "model": MODEL, "prompt": prompt, "n": "1", "size": f"{W}x{H}", "quality": quality,
            "output_format": "png"}, [("image[]", "capture.png", image_png), ("mask", "mask.png", mask_png)],
            timeout)
    try:
        b64 = resp["data"][0]["b64_json"]
    except (KeyError, IndexError, TypeError):
        raise ApiError(f"OpenAI returned no image: {str(resp)[:300]}") from None
    return base64.b64decode(b64), resp.get("usage") or {}


def cost_usd(usage):
    """Estimated USD cost of one call from its `usage` block."""
    if not usage:
        return None
    ind = usage.get("input_tokens_details") or {}
    img_in = ind.get("image_tokens", 0) or 0
    txt_in = ind.get("text_tokens", max((usage.get("input_tokens") or 0) - img_in, 0)) or 0
    outd = usage.get("output_tokens_details") or {}
    img_out = outd.get("image_tokens", usage.get("output_tokens") or 0) or 0
    return (txt_in * PRICES["text_in"] + img_in * PRICES["image_in"] + img_out * PRICES["image_out"]) / 1e6


# --------------------------------------------------------------------------------------------
# local settings file (key + stats); survives restarts, addon reinstalls and unsaved prefs
# --------------------------------------------------------------------------------------------

def load_settings(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_settings(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)
