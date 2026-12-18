"""CLI de prueba: ``python -m conga6090 <orden>``.

* La contraseña se pide con ``getpass`` solo cuando hace falta y **nunca se guarda**.
* El token de sesión se guarda fuera del proyecto, en ``~/.conga6090/session.json``
  (``logout`` lo borra), para no pedir la contraseña cada vez.
* Las consultas (estado, mapa, estancias, historial) se espacian al menos 30 s entre
  ejecuciones, para no hacer peticiones en bucle a Cecotec.
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import aiohttp

from . import const
from .client import CongaClient
from .exceptions import CongaAuthError, CongaError
from .models import RobotStatus

SESSION_FILE = Path(os.environ.get("CONGA6090_SESSION", Path.home() / ".conga6090" / "session.json"))

STATE_ES = {
    "docked": "en la base",
    "idle": "parado",
    "cleaning": "limpiando",
    "paused": "en pausa",
    "returning": "volviendo a la base",
    "error": "con un fallo",
    "unknown": "desconocido",
}

QUERY_COMMANDS = {"status", "rooms", "map", "history", "devices"}


# ---------------------------------------------------------------- sesión local

def load_session() -> dict[str, Any]:
    try:
        return json.loads(SESSION_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_session(data: dict[str, Any]) -> None:
    SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
    data = {k: v for k, v in data.items() if k != "password"}  # por si acaso: nunca la contraseña
    SESSION_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        os.chmod(SESSION_FILE, 0o600)
    except OSError:
        pass


def wait_query_slot(session: dict[str, Any]) -> None:
    last = float(session.get("last_query", 0))
    remaining = const.MIN_QUERY_INTERVAL - (time.time() - last)
    if remaining > 0:
        print(f"(esperando {remaining:.0f} s para no consultar más de una vez cada "
              f"{const.MIN_QUERY_INTERVAL:.0f} s)", file=sys.stderr)
        time.sleep(remaining)
    session["last_query"] = time.time()
    save_session(session)


# ---------------------------------------------------------------- formato

def fmt_status(st: RobotStatus) -> str:
    lines = [
        f"Estado:        {STATE_ES.get(st.state, st.state)} (workMode={st.work_mode})",
        f"Batería:       {st.battery} %" + (" (cargando/en base)" if st.charging else ""),
        f"Código:        {st.fault_code}",
    ]
    if st.state in ("cleaning", "paused", "returning"):
        lines.append(f"Limpieza:      {st.clean_time_min} min, {st.clean_area_m2:.1f} m²"
                     + (f", estancia {st.cleaning_room_id}" if st.cleaning_room_id else ""))
    return "\n".join(lines)


# ---------------------------------------------------------------- ejecución

async def connect(http: aiohttp.ClientSession, args: argparse.Namespace,
                  session: dict[str, Any]) -> CongaClient:
    username = args.user or os.environ.get("CONGA6090_USER") or session.get("username")
    if not username:
        username = input("Usuario (correo de la cuenta Cecotec): ").strip()
    token = session.get("token") if session.get("username") == username else None
    user_id = session.get("user_id") if token else None
    client = CongaClient(http, username, token=token, user_id=user_id)
    try:
        await client.connect()
    except CongaAuthError:
        await client.close()
        password = getpass.getpass(f"Contraseña de Cecotec para {username} (no se guarda): ")
        client = CongaClient(http, username, password)
        del password
        await client.connect()
    session.update(username=username, token=client.token, user_id=client.user_id)
    if client.bind_list and session.get("robot_id") not in client.bind_list:
        session["robot_id"] = client.bind_list[0]
    save_session(session)
    return client


def pick_robot(args: argparse.Namespace, client: CongaClient, session: dict[str, Any]) -> int:
    if args.robot:
        return int(args.robot)
    if session.get("robot_id") in client.bind_list:
        return int(session["robot_id"])
    if client.bind_list:
        return client.bind_list[0]
    raise CongaError("la cuenta no tiene robots vinculados")


def confirm(text: str, assume_yes: bool) -> bool:
    if assume_yes:
        return True
    return input(f"{text} [s/N] ").strip().lower() in ("s", "si", "sí", "y", "yes")


async def run(args: argparse.Namespace) -> int:
    session = load_session()
    if args.cmd == "logout":
        if SESSION_FILE.exists():
            SESSION_FILE.unlink()
        print("Sesión local borrada.")
        return 0
    if args.cmd in QUERY_COMMANDS:
        wait_query_slot(session)

    async with aiohttp.ClientSession() as http:
        client = await connect(http, args, session)
        try:
            robot = pick_robot(args, client, session)
            return await dispatch(args, client, robot)
        finally:
            await client.close()


async def dispatch(args: argparse.Namespace, client: CongaClient, robot: int) -> int:
    cmd = args.cmd
    if cmd == "login":
        print(f"Sesión iniciada. Robots vinculados: {len(client.bind_list)}. "
              f"Token guardado en {SESSION_FILE} (fuera del proyecto).")
    elif cmd == "devices":
        for d in await client.get_devices():
            print(f"{d.robot_id}  {d.name}  modelo {d.model}  firmware {d.firmware}  "
                  f"{'en línea' if d.online else 'desconectado'}")
    elif cmd == "status":
        print(fmt_status(await client.get_status(robot, force=True)))
    elif cmd == "rooms":
        for r in await client.get_rooms(robot):
            print(f"{r.room_id:>4}  {r.name}")
    elif cmd == "map":
        m = await client.get_map(robot, force=True)
        png = m.render_png(scale=args.scale)
        Path(args.out).write_bytes(png)
        print(f"Mapa guardado en {args.out} ({len(m.rooms)} estancias, {len(png) // 1024} KB)")
    elif cmd == "history":
        for rec in await client.get_history(robot, days=args.days):
            print(f"{rec.begin.astimezone():%d-%m-%Y %H:%M}  {rec.duration_min:>3} min  "
                  f"{rec.area_m2:>6.1f} m²  estado {rec.status}")
    elif cmd == "clean":
        rooms = await client.get_rooms(robot)
        names = {r.room_id: r.name for r in rooms}
        if args.room:
            target = ", ".join(f"{i} ({names.get(i, '?')})" for i in args.room)
            if not confirm(f"El robot va a limpiar: {target}. ¿Seguir?", args.yes):
                return 1
            await client.clean_rooms(robot, args.room)
        else:
            if not confirm("El robot va a limpiar TODA la casa. ¿Seguir?", args.yes):
                return 1
            await client.clean_all(robot)
        print("Orden aceptada por el robot.")
    elif cmd == "pause":
        await client.pause(robot)
        print("Pausado.")
    elif cmd == "resume":
        await client.resume(robot)
        print("Reanudado.")
    elif cmd == "stop":
        await client.stop(robot)
        print("Parado.")
    elif cmd == "home":
        await client.return_to_base(robot)
        print("Volviendo a la base.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m conga6090",
                                description="Prueba de la API de la Cecotec Conga 6090.")
    p.add_argument("--user", help="correo de la cuenta (o variable CONGA6090_USER)")
    p.add_argument("--robot", type=int, help="id del robot (por defecto, el primero)")
    p.add_argument("-v", "--verbose", action="store_true", help="registro detallado")
    sub = p.add_subparsers(dest="cmd", required=True, metavar="orden")
    sub.add_parser("login", help="iniciar sesión y guardar el token")
    sub.add_parser("logout", help="borrar la sesión local")
    sub.add_parser("devices", help="robots vinculados")
    sub.add_parser("status", help="estado del robot")
    sub.add_parser("rooms", help="estancias del mapa")
    sp = sub.add_parser("map", help="guardar el mapa en PNG")
    sp.add_argument("--out", default="mapa.png")
    sp.add_argument("--scale", type=int, default=4)
    sp = sub.add_parser("history", help="historial de limpiezas")
    sp.add_argument("--days", type=int, default=60)
    sp = sub.add_parser("clean", help="limpiar toda la casa o estancias concretas")
    sp.add_argument("--room", type=int, action="append", help="id de estancia (repetible)")
    sp.add_argument("-y", "--yes", action="store_true", help="no pedir confirmación")
    sub.add_parser("pause", help="pausar")
    sub.add_parser("resume", help="reanudar")
    sub.add_parser("stop", help="parar (sin verificar)")
    sub.add_parser("home", help="volver a la base")
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    if args.verbose:
        import logging
        logging.basicConfig(level=logging.DEBUG)
    try:
        return asyncio.run(run(args))
    except CongaAuthError as err:
        print(f"Error de autenticación: {err}", file=sys.stderr)
    except CongaError as err:
        print(f"Error: {err}", file=sys.stderr)
    except KeyboardInterrupt:
        print("Cancelado.", file=sys.stderr)
    return 1
