"""Addon de mitmproxy: registro resumido y sin secretos de la captura.

Escribe una línea por evento en el fichero indicado por la opción `capture_log`
(por defecto captures/live.log). No guarda cuerpos, cabeceras ni query strings:
solo hora, tipo, destino, ruta, estado, tamaños y duración, para poder ver en
directo si llega tráfico y detectar respuestas vacías, errores o lentitud.
El contenido completo queda en el .flow que se graba con -w.
"""
from __future__ import annotations

import asyncio
import time
from pathlib import Path

from mitmproxy import ctx, http, tcp, udp

# Parada ordenada: si existe este fichero, mitmdump se cierra guardando en el
# .flow también las conexiones que siguen abiertas (p. ej. el WebSocket).
STOP_FILE = Path(__file__).resolve().parent.parent / "captures" / "STOP"


class CaptureLog:
    def load(self, loader):
        loader.add_option("capture_log", str, "captures/live.log", "Fichero de registro resumido")

    def running(self):
        self._task = asyncio.get_running_loop().create_task(self._watch_stop())

    async def _watch_stop(self):
        while True:
            if STOP_FILE.exists():
                STOP_FILE.unlink()
                self._w("STOP: cierre ordenado solicitado")
                ctx.master.shutdown()
                return
            await asyncio.sleep(2)

    # --- WebSocket ---
    def websocket_start(self, flow: http.HTTPFlow) -> None:
        self._w(f"WS open  {flow.request.pretty_host}:{flow.request.port}")

    def websocket_message(self, flow: http.HTTPFlow) -> None:
        m = flow.websocket.messages[-1]
        arrow = "C->S" if m.from_client else "S->C"
        self._w(f"WS {arrow} {m.type.name} {len(m.content)}B head={m.content[:8].hex()}")

    def websocket_end(self, flow: http.HTTPFlow) -> None:
        self._w(f"WS close {flow.request.pretty_host} msgs={len(flow.websocket.messages)} code={flow.websocket.close_code}")

    def _w(self, line: str) -> None:
        p = Path(ctx.options.capture_log)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {line}\n")

    # --- HTTP ---
    def response(self, flow: http.HTTPFlow) -> None:
        req, res = flow.request, flow.response
        dur = (res.timestamp_end or time.time()) - req.timestamp_start
        path = req.path.split("?", 1)[0]
        self._w(
            f"HTTP {req.method} {req.pretty_host}:{req.port}{path} -> {res.status_code} "
            f"req={len(req.raw_content or b'')}B res={len(res.raw_content or b'')}B {dur*1000:.0f}ms"
        )

    def error(self, flow: http.HTTPFlow) -> None:
        self._w(f"HTTP-ERROR {flow.request.pretty_host}{flow.request.path.split('?',1)[0]}: {flow.error}")

    # --- TCP en bruto ---
    def tcp_start(self, flow: tcp.TCPFlow) -> None:
        self._w(f"TCP open  {flow.server_conn.address} (sni={flow.server_conn.sni})")

    def tcp_message(self, flow: tcp.TCPFlow) -> None:
        m = flow.messages[-1]
        arrow = "C->S" if m.from_client else "S->C"
        self._w(f"TCP {arrow} {flow.server_conn.address} {len(m.content)}B head={m.content[:12].hex()}")

    def tcp_end(self, flow: tcp.TCPFlow) -> None:
        self._w(f"TCP close {flow.server_conn.address} msgs={len(flow.messages)}")

    def tcp_error(self, flow: tcp.TCPFlow) -> None:
        self._w(f"TCP-ERROR {flow.server_conn.address}: {flow.error}")

    # --- UDP (DNS, etc.) ---
    def udp_start(self, flow: udp.UDPFlow) -> None:
        self._w(f"UDP open  {flow.server_conn.address}")

    # --- TLS ---
    def tls_failed_client(self, data) -> None:
        self._w(f"TLS-FAIL cliente rechazó el certificado: sni={data.context.client.sni} ({data.conn.error})")


addons = [CaptureLog()]
