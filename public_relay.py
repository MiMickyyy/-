#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlparse


ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "relay.db"
WEB_ROOT = ROOT / "web"
INDEX_PATH = WEB_ROOT / "index.html"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def utcnow_iso() -> str:
    return utcnow().isoformat()


def json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


class RelayError(Exception):
    pass


class RelayStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS devices (
                    device_id TEXT PRIMARY KEY,
                    pair_token TEXT NOT NULL UNIQUE,
                    device_name TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    last_status_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS commands (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    device_id TEXT NOT NULL,
                    command_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    result_json TEXT,
                    error_text TEXT,
                    FOREIGN KEY(device_id) REFERENCES devices(device_id)
                );
                """
            )
            self._conn.commit()

    def heartbeat(
        self,
        *,
        device_id: str,
        pair_token: str,
        device_name: str,
        snapshot: Dict[str, Any],
    ) -> None:
        status_json = json_dumps(snapshot)
        now = utcnow_iso()
        with self._lock:
            row = self._conn.execute(
                "SELECT device_id, pair_token FROM devices WHERE device_id = ?",
                (device_id,),
            ).fetchone()
            if row is None:
                self._conn.execute(
                    """
                    INSERT INTO devices (
                        device_id, pair_token, device_name, created_at, last_seen_at, last_status_json
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (device_id, pair_token, device_name, now, now, status_json),
                )
            else:
                if row["pair_token"] != pair_token:
                    raise RelayError("pair token 与已注册设备不匹配")
                self._conn.execute(
                    """
                    UPDATE devices
                    SET device_name = ?, last_seen_at = ?, last_status_json = ?
                    WHERE device_id = ?
                    """,
                    (device_name, now, status_json, device_id),
                )
            self._conn.commit()

    def _device_row_by_pair_token(self, pair_token: str) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM devices WHERE pair_token = ?",
            (pair_token,),
        ).fetchone()

    def _device_row_by_id_and_token(self, device_id: str, pair_token: str) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM devices WHERE device_id = ? AND pair_token = ?",
            (device_id, pair_token),
        ).fetchone()

    def get_device_view(self, pair_token: str) -> Dict[str, Any]:
        with self._lock:
            row = self._device_row_by_pair_token(pair_token)
            if row is None:
                raise RelayError("找不到这个配对令牌对应的设备。请先启动本地代理。")
            last_seen = datetime.fromisoformat(row["last_seen_at"])
            online = utcnow() - last_seen <= timedelta(seconds=15)
            snapshot = json.loads(row["last_status_json"])
            commands = [
                {
                    "id": cmd["id"],
                    "command_type": cmd["command_type"],
                    "status": cmd["status"],
                    "created_at": cmd["created_at"],
                    "updated_at": cmd["updated_at"],
                    "error_text": cmd["error_text"],
                    "result": json.loads(cmd["result_json"]) if cmd["result_json"] else None,
                }
                for cmd in self._conn.execute(
                    """
                    SELECT id, command_type, status, created_at, updated_at, error_text, result_json
                    FROM commands
                    WHERE device_id = ?
                    ORDER BY id DESC
                    LIMIT 20
                    """,
                    (row["device_id"],),
                ).fetchall()
            ]
        return {
            "device_id": row["device_id"],
            "pair_token": row["pair_token"],
            "device_name": row["device_name"],
            "created_at": row["created_at"],
            "last_seen_at": row["last_seen_at"],
            "online": online,
            "snapshot": snapshot,
            "recent_commands": commands,
        }

    def create_command(self, pair_token: str, command_type: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        now = utcnow_iso()
        with self._lock:
            row = self._device_row_by_pair_token(pair_token)
            if row is None:
                raise RelayError("设备还没有连上服务器，请先启动本地代理。")
            cursor = self._conn.execute(
                """
                INSERT INTO commands (
                    device_id, command_type, payload_json, status, created_at, updated_at
                ) VALUES (?, ?, ?, 'pending', ?, ?)
                """,
                (row["device_id"], command_type, json_dumps(payload), now, now),
            )
            self._conn.commit()
            command_id = int(cursor.lastrowid)
        return {
            "id": command_id,
            "command_type": command_type,
            "payload": payload,
            "status": "pending",
            "created_at": now,
        }

    def take_next_command(self, device_id: str, pair_token: str) -> Optional[Dict[str, Any]]:
        now = utcnow_iso()
        with self._lock:
            device = self._device_row_by_id_and_token(device_id, pair_token)
            if device is None:
                raise RelayError("设备未注册或 pair token 不正确")
            row = self._conn.execute(
                """
                SELECT id, command_type, payload_json, created_at
                FROM commands
                WHERE device_id = ? AND status = 'pending'
                ORDER BY id ASC
                LIMIT 1
                """,
                (device_id,),
            ).fetchone()
            if row is None:
                return None
            self._conn.execute(
                "UPDATE commands SET status = 'taken', updated_at = ? WHERE id = ?",
                (now, row["id"]),
            )
            self._conn.commit()
        return {
            "id": row["id"],
            "command_type": row["command_type"],
            "payload": json.loads(row["payload_json"]),
            "created_at": row["created_at"],
        }

    def complete_command(
        self,
        *,
        device_id: str,
        pair_token: str,
        command_id: int,
        success: bool,
        result: Optional[Dict[str, Any]],
        error_text: Optional[str],
    ) -> None:
        now = utcnow_iso()
        with self._lock:
            device = self._device_row_by_id_and_token(device_id, pair_token)
            if device is None:
                raise RelayError("设备未注册或 pair token 不正确")
            self._conn.execute(
                """
                UPDATE commands
                SET status = ?, updated_at = ?, result_json = ?, error_text = ?
                WHERE id = ? AND device_id = ?
                """,
                (
                    "done" if success else "error",
                    now,
                    json_dumps(result or {}) if result is not None else None,
                    error_text,
                    command_id,
                    device_id,
                ),
            )
            self._conn.commit()


class RelayHandler(BaseHTTPRequestHandler):
    store: RelayStore

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _read_json(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8") if length > 0 else ""
        return json.loads(raw) if raw.strip() else {}

    def _send_json(self, payload: Dict[str, Any], status: int = 200) -> None:
        body = json_dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, file_path: Path, content_type: str) -> None:
        body = file_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle_error(self, exc: Exception) -> None:
        status = 400 if isinstance(exc, RelayError) else 500
        payload = {"error": str(exc)}
        self._send_json(payload, status=status)

    def do_GET(self) -> None:
        try:
            parsed = urlparse(self.path)
            if parsed.path == "/":
                self._send_file(INDEX_PATH, "text/html; charset=utf-8")
                return
            if parsed.path == "/health":
                self._send_json({"ok": True, "now": utcnow_iso()})
                return
            if parsed.path == "/api/ui/device":
                pair_token = parse_qs(parsed.query).get("pair_token", [""])[0].strip()
                if not pair_token:
                    raise RelayError("缺少 pair_token")
                self._send_json(self.store.get_device_view(pair_token))
                return
            self._send_json({"error": "Not found"}, status=404)
        except Exception as exc:
            self._handle_error(exc)

    def do_POST(self) -> None:
        try:
            body = self._read_json()
            if self.path == "/api/agent/heartbeat":
                self.store.heartbeat(
                    device_id=str(body["device_id"]).strip(),
                    pair_token=str(body["pair_token"]).strip(),
                    device_name=str(body.get("device_name") or "Unnamed Mac").strip(),
                    snapshot=body.get("snapshot") or {},
                )
                self._send_json({"ok": True, "server_time": utcnow_iso()})
                return
            if self.path == "/api/agent/poll":
                command = self.store.take_next_command(
                    device_id=str(body["device_id"]).strip(),
                    pair_token=str(body["pair_token"]).strip(),
                )
                self._send_json({"command": command, "server_time": utcnow_iso()})
                return
            if self.path == "/api/agent/command-result":
                self.store.complete_command(
                    device_id=str(body["device_id"]).strip(),
                    pair_token=str(body["pair_token"]).strip(),
                    command_id=int(body["command_id"]),
                    success=bool(body.get("success")),
                    result=body.get("result"),
                    error_text=body.get("error_text"),
                )
                self._send_json({"ok": True})
                return
            if self.path == "/api/ui/command":
                pair_token = str(body.get("pair_token", "")).strip()
                command_type = str(body.get("command_type", "")).strip()
                payload = body.get("payload") or {}
                if not pair_token:
                    raise RelayError("缺少 pair_token")
                if not command_type:
                    raise RelayError("缺少 command_type")
                command = self.store.create_command(pair_token, command_type, payload)
                self._send_json({"ok": True, "command": command})
                return
            self._send_json({"error": "Not found"}, status=404)
        except Exception as exc:
            self._handle_error(exc)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Public relay server for WeChat click web frontend")
    parser.add_argument("--host", default="0.0.0.0", help="Bind host, default 0.0.0.0")
    parser.add_argument("--port", type=int, default=8080, help="Bind port, default 8080")
    parser.add_argument("--db", default=str(DB_PATH), help="SQLite database path")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if not INDEX_PATH.exists():
        raise SystemExit(f"缺少前端文件: {INDEX_PATH}")

    store = RelayStore(Path(args.db))
    handler_cls = type("RelayRequestHandler", (RelayHandler,), {})
    handler_cls.store = store
    server = ThreadingHTTPServer((args.host, args.port), handler_cls)
    print(f"公网中继已启动: http://{args.host}:{args.port}")
    print("建议生产环境放在 Nginx/Caddy 后面并开启 HTTPS。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n收到中断，正在关闭服务...")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
