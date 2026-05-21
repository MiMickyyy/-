#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import secrets
import socket
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from timed_wechat_click import AppConfig, AppError, BotApp, make_test_target


ROOT = Path(__file__).resolve().parent
DEFAULT_STATE_PATH = ROOT / "agent_state.json"
DEFAULT_CONFIG_PATH = ROOT / "config.json"


def json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def load_json(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: Dict[str, Any]) -> None:
    path.write_text(json_dumps(data) + "\n", encoding="utf-8")


def http_post_json(url: str, payload: Dict[str, Any], timeout: float = 10.0) -> Dict[str, Any]:
    data = json_dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        body = response.read().decode("utf-8")
    return json.loads(body) if body.strip() else {}


def build_pair_link(server_url: str, pair_token: str) -> str:
    base = server_url.rstrip("/")
    query = urllib.parse.urlencode({"pair_token": pair_token})
    return f"{base}/?{query}"


class Agent:
    def __init__(
        self,
        *,
        server_url: str,
        state_path: Path,
        config_path: Path,
        device_name: Optional[str],
        poll_interval_sec: float,
    ) -> None:
        self.server_url = server_url.rstrip("/")
        self.state_path = state_path
        self.config_path = config_path
        self.poll_interval_sec = poll_interval_sec
        self.state = self._load_or_create_state(device_name=device_name)
        self.app = BotApp(config_path)
        self.app.sync_clock()

    def _load_or_create_state(self, device_name: Optional[str]) -> Dict[str, Any]:
        state = load_json(self.state_path)
        if not state:
            state = {
                "device_id": uuid.uuid4().hex,
                "pair_token": secrets.token_urlsafe(18),
                "device_name": device_name or socket.gethostname(),
            }
            save_json(self.state_path, state)
            return state
        if device_name:
            state["device_name"] = device_name
            save_json(self.state_path, state)
        return state

    @property
    def device_id(self) -> str:
        return str(self.state["device_id"])

    @property
    def pair_token(self) -> str:
        return str(self.state["pair_token"])

    @property
    def device_name(self) -> str:
        return str(self.state["device_name"])

    def heartbeat(self) -> None:
        payload = {
            "device_id": self.device_id,
            "pair_token": self.pair_token,
            "device_name": self.device_name,
            "snapshot": self.app.snapshot(),
        }
        http_post_json(f"{self.server_url}/api/agent/heartbeat", payload, timeout=8.0)

    def poll_command(self) -> Optional[Dict[str, Any]]:
        payload = {
            "device_id": self.device_id,
            "pair_token": self.pair_token,
        }
        response = http_post_json(f"{self.server_url}/api/agent/poll", payload, timeout=8.0)
        return response.get("command")

    def report_result(
        self,
        *,
        command_id: int,
        success: bool,
        result: Optional[Dict[str, Any]],
        error_text: Optional[str],
    ) -> None:
        payload = {
            "device_id": self.device_id,
            "pair_token": self.pair_token,
            "command_id": command_id,
            "success": success,
            "result": result,
            "error_text": error_text,
        }
        http_post_json(f"{self.server_url}/api/agent/command-result", payload, timeout=8.0)

    def execute_command(self, command: Dict[str, Any]) -> Dict[str, Any]:
        command_type = command["command_type"]
        payload = command.get("payload") or {}

        if command_type == "save_config":
            config = AppConfig.from_mapping(payload.get("config") or {})
            self.app.save_config(config)
            return {"config": self.app.config.to_json_dict(), "snapshot": self.app.snapshot()}

        if command_type == "reload_config":
            self.app.reload_config()
            return {"config": self.app.config.to_json_dict(), "snapshot": self.app.snapshot()}

        if command_type == "sync_time":
            clock = self.app.sync_clock()
            return {"clock": clock.as_dict(), "snapshot": self.app.snapshot()}

        if command_type == "probe_latency_once":
            latency = self.app.probe_latency_once()
            return {"latency": latency, "snapshot": self.app.snapshot()}

        if command_type == "start_latency_probe":
            latency = self.app.start_latency_probe()
            return {"latency": latency, "snapshot": self.app.snapshot()}

        if command_type == "stop_latency_probe":
            latency = self.app.stop_latency_probe()
            return {"latency": latency, "snapshot": self.app.snapshot()}

        if command_type == "calibrate_and_save":
            countdown_sec = int(payload.get("countdown_sec", self.app.config.click_confirm_countdown_sec))
            click_x, click_y = self.app.calibrate(countdown_sec)
            updated = self.app.config.with_overrides(
                click_x=click_x,
                click_y=click_y,
                click_confirm_countdown_sec=countdown_sec,
            )
            self.app.save_config(updated)
            return {
                "click_x": click_x,
                "click_y": click_y,
                "config": updated.to_json_dict(),
                "snapshot": self.app.snapshot(),
            }

        if command_type == "start_run":
            snapshot = self.app.start_run(
                dry_run_override=payload.get("dry_run"),
                target_time_override=payload.get("target_time"),
                target_date_override=payload.get("target_date"),
                delay_ms_override=payload.get("send_delay_ms"),
                confirm_text=payload.get("confirm_text"),
                sync_time_first=True,
            )
            return {"snapshot": snapshot}

        if command_type == "test_dry_run":
            seconds_from_now = int(payload.get("seconds_from_now", 5))
            target_time, target_date = make_test_target(
                self.app.clock.adjusted_now(),
                seconds_from_now,
            )
            snapshot = self.app.start_run(
                dry_run_override=True,
                target_time_override=target_time,
                target_date_override=target_date,
                delay_ms_override=0,
                confirm_text=None,
                sync_time_first=True,
            )
            return {"snapshot": snapshot}

        if command_type == "stop_run":
            snapshot = self.app.stop_run()
            return {"snapshot": snapshot}

        if command_type == "record_feedback":
            snapshot = self.app.record_feedback(
                run_id=str(payload.get("run_id", "")).strip(),
                observed_delta_ms=float(payload.get("observed_delta_ms")),
                notes=payload.get("notes"),
            )
            return {"snapshot": snapshot}

        if command_type == "apply_recommended_delay":
            snapshot = self.app.apply_recommended_delay()
            return {"snapshot": snapshot}

        raise AppError(f"不支持的命令类型: {command_type}")

    def run_forever(self) -> int:
        print(f"本地代理已启动，设备名: {self.device_name}")
        print(f"配对令牌: {self.pair_token}")
        print(f"网页配对地址: {build_pair_link(self.server_url, self.pair_token)}")
        print("提示：如果你是从 Terminal/iTerm 启动本地代理，需要先给该终端开启 macOS 辅助功能权限。")
        print("开始连接公网中继…")

        while True:
            try:
                self.heartbeat()
                command = self.poll_command()
                if command:
                    command_id = int(command["id"])
                    command_type = command["command_type"]
                    print(f"收到命令 #{command_id}: {command_type}")
                    try:
                        result = self.execute_command(command)
                        self.report_result(
                            command_id=command_id,
                            success=True,
                            result=result,
                            error_text=None,
                        )
                        print(f"命令 #{command_id} 完成: {command_type}")
                    except Exception as exc:
                        error_text = f"{exc}\n{traceback.format_exc()}"
                        self.report_result(
                            command_id=command_id,
                            success=False,
                            result={"snapshot": self.app.snapshot()},
                            error_text=error_text,
                        )
                        print(f"命令 #{command_id} 失败: {exc}", file=sys.stderr)
                time.sleep(self.poll_interval_sec)
            except urllib.error.URLError as exc:
                print(f"网络错误，稍后重试: {exc}", file=sys.stderr)
                time.sleep(max(self.poll_interval_sec, 2.0))
            except KeyboardInterrupt:
                print("\n收到中断，正在退出本地代理…")
                return 0
            except Exception as exc:
                print(f"代理异常，稍后重试: {exc}", file=sys.stderr)
                time.sleep(max(self.poll_interval_sec, 2.0))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Local macOS agent for the public WeChat click frontend")
    parser.add_argument("--server", required=True, help="公网中继地址，例如 https://example.com")
    parser.add_argument("--device-name", help="设备名称，默认使用主机名")
    parser.add_argument("--state-file", default=str(DEFAULT_STATE_PATH), help="本地代理状态文件")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="本地点击配置文件")
    parser.add_argument("--poll-interval", type=float, default=1.0, help="轮询间隔秒数，默认 1")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    agent = Agent(
        server_url=args.server,
        state_path=Path(args.state_file),
        config_path=Path(args.config),
        device_name=args.device_name,
        poll_interval_sec=max(args.poll_interval, 0.5),
    )
    return agent.run_forever()


if __name__ == "__main__":
    raise SystemExit(main())
