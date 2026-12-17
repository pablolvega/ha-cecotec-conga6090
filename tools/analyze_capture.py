"""Vuelca una captura .flow de mitmproxy en forma legible y SIN SECRETOS.

Uso:
    python -I tools/analyze_capture.py captures/conga-XXXX.flow [--full] [--grep TEXTO]

- Decodifica el WebSocket wss://tcp-cecotec.3irobotix.net:9090 (JSON con
  `content`/`data` anidados como cadenas JSON) y las peticiones HTTP.
- Tapa tokens, contraseñas, correos, claves, firmas e identificadores
  personales antes de imprimir (ver REDACT_KEYS / patrones).
- Los mensajes binarios solo se resumen (tamaño y cabecera).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys

from mitmproxy import http, io

REDACT_KEYS = re.compile(
    r"(?i)^(token|accesstoken|access_token|refreshtoken|refresh_token|authorization|auth|"
    r"password|passwd|pwd|pass|email|mail|username|account|phone|mobile|nickname|"
    r"sign|signature|secret|key|appkey|sessionid|session|cookie|uuid|sn|mac|"
    r"imei|deviceid|clientid|userid|uid|ownerid|robotsn|wifiname|ssid|ip|"
    r"sweepimgurl|url|headurl|avatar|lat|lng|longitude|latitude|address)$"
)
RE_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
RE_JWT = re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]+")
RE_HEXLONG = re.compile(r"\b[0-9a-fA-F]{32,}\b")
RE_QS_SECRET = re.compile(r"(?i)((?:token|sign|key|auth|signature|expires)=)[^&\s\"]+")


def redact_str(s: str) -> str:
    s = RE_EMAIL.sub("<EMAIL>", s)
    s = RE_JWT.sub("<JWT>", s)
    s = RE_QS_SECRET.sub(r"\1<REDACTED>", s)
    s = RE_HEXLONG.sub("<HEX>", s)
    return s


def maybe_json(v):
    if isinstance(v, str) and v[:1] in "{[":
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


def redact(o, key: str = ""):
    if isinstance(o, dict):
        return {k: redact(maybe_json(v), k) for k, v in o.items()}
    if isinstance(o, list):
        return [redact(maybe_json(v), key) for v in o]
    if key and REDACT_KEYS.match(key) and o not in (None, "", 0):
        return f"<{key.upper()}>"
    if isinstance(o, str):
        return redact_str(o)
    return o


def ts(t: float) -> str:
    return dt.datetime.fromtimestamp(t).strftime("%H:%M:%S.%f")[:-3]


def short(o, full: bool) -> str:
    s = json.dumps(o, ensure_ascii=False)
    return s if full or len(s) < 900 else s[:900] + f"… (+{len(s) - 900} chars)"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("flow")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--grep")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    with open(a.flow, "rb") as f:
        flows = list(io.FlowReader(f).stream())
    events = []
    for fl in flows:
        if not isinstance(fl, http.HTTPFlow):
            continue
        r = fl.request
        if fl.websocket:
            for m in fl.websocket.messages:
                d = "C->S" if m.from_client else "S->C"
                if m.type.name == "TEXT":
                    body = redact(json.loads(m.content))
                    events.append((m.timestamp, f"WS {d} {short(body, a.full)}"))
                else:
                    events.append((m.timestamp, f"WS {d} BINARY {len(m.content)}B head={m.content[:16].hex()}"))
        else:
            path = redact_str(r.path)
            body = r.get_text(strict=False) or ""
            line = f"HTTP {r.method} {r.pretty_host}:{r.port}{path}"
            if body:
                line += f"\n    req: {short(redact(maybe_json(body)), a.full)}"
            if fl.response:
                ct = fl.response.headers.get("content-type", "")
                rb = fl.response.get_text(strict=False) if "json" in ct or "text" in ct else None
                line += f"\n    res: {fl.response.status_code} {ct} {len(fl.response.raw_content or b'')}B"
                if rb:
                    line += f" {short(redact(maybe_json(rb)), a.full)}"
            events.append((r.timestamp_start, line))
    for t, line in sorted(events):
        if a.grep and a.grep.lower() not in line.lower():
            continue
        print(ts(t), line)


if __name__ == "__main__":
    main()
