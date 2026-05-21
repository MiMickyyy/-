#!/usr/bin/env python3
"""
timed_wechat_click.py

macOS local utility for one-time, fixed-coordinate clicking at a scheduled time.

Safety boundaries implemented:
- No WeChat API usage
- No scraping, hooking, reversing, packet capture, or protocol simulation
- No contact / comment box discovery
- No looping or bulk sending
- User manually opens the comment window and types the content
- Script only clicks once at a pre-calibrated screen coordinate
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import statistics
import subprocess
import sys
import threading
import time
import traceback
import uuid
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time as dt_time, timedelta
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Deque, Dict, Optional

try:
    import ntplib  # type: ignore
except Exception:
    ntplib = None

try:
    import pyautogui  # type: ignore

    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = 0
except Exception:
    pyautogui = None


CONFIG_FILENAME = "config.json"
RUN_HISTORY_FILENAME = "run_history.json"
WARNING_SOUND = "/System/Library/Sounds/Ping.aiff"
LOCAL_TZ = datetime.now().astimezone().tzinfo
LOCAL_WEB_PATH = Path(__file__).resolve().parent / "web" / "local_index.html"


DEFAULT_CONFIG: Dict[str, Any] = {
    "target_time": "18:00:05",
    "target_date": None,
    "send_delay_ms": 120,
    "ntp_servers": ["time.apple.com", "pool.ntp.org", "time.google.com"],
    "latency_probe_host": "www.qq.com",
    "latency_probe_interval_sec": 1,
    "click_confirm_countdown_sec": 5,
    "dry_run": True,
    "click_x": None,
    "click_y": None,
}


WEB_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>朋友圈抢车bot</title>
  <style>
    :root {
      --bg: #08120d;
      --panel: rgba(15, 34, 24, 0.82);
      --panel-strong: rgba(21, 46, 33, 0.95);
      --line: rgba(117, 196, 146, 0.22);
      --line-strong: rgba(117, 196, 146, 0.45);
      --text: #edf9ef;
      --muted: #a7c8af;
      --accent: #66e38f;
      --accent-strong: #2ecf6d;
      --warning: #ffd166;
      --danger: #ff7a7a;
      --shadow: 0 24px 60px rgba(0, 0, 0, 0.38);
      --radius: 22px;
      --radius-sm: 14px;
    }

    * { box-sizing: border-box; }

    body {
      margin: 0;
      min-height: 100vh;
      font-family: "Avenir Next", "PingFang SC", "Helvetica Neue", sans-serif;
      color: var(--text);
      background:
        radial-gradient(circle at 12% 18%, rgba(96, 255, 151, 0.16), transparent 28%),
        radial-gradient(circle at 85% 8%, rgba(46, 207, 109, 0.12), transparent 22%),
        radial-gradient(circle at 70% 82%, rgba(255, 209, 102, 0.10), transparent 20%),
        linear-gradient(145deg, #06110c 0%, #0a1811 42%, #0d2217 100%);
      overflow-x: hidden;
    }

    body::before,
    body::after {
      content: "";
      position: fixed;
      width: 340px;
      height: 340px;
      border-radius: 50%;
      filter: blur(60px);
      opacity: 0.28;
      pointer-events: none;
      z-index: 0;
    }

    body::before {
      top: -80px;
      right: -80px;
      background: rgba(73, 221, 127, 0.35);
    }

    body::after {
      bottom: -120px;
      left: -80px;
      background: rgba(255, 209, 102, 0.22);
    }

    .page {
      position: relative;
      z-index: 1;
      width: min(1220px, calc(100vw - 28px));
      margin: 22px auto 60px;
      animation: rise 520ms ease-out;
    }

    @keyframes rise {
      from { opacity: 0; transform: translateY(14px); }
      to { opacity: 1; transform: translateY(0); }
    }

    .hero {
      display: grid;
      grid-template-columns: 1.4fr 0.9fr;
      gap: 18px;
      margin-bottom: 18px;
    }

    .card {
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: var(--radius);
      box-shadow: var(--shadow);
      backdrop-filter: blur(18px);
    }

    .hero-main {
      padding: 28px 28px 24px;
      background:
        linear-gradient(135deg, rgba(102, 227, 143, 0.10), rgba(102, 227, 143, 0.02)),
        var(--panel-strong);
      overflow: hidden;
      position: relative;
    }

    .hero-main::after {
      content: "";
      position: absolute;
      inset: auto -30px -80px auto;
      width: 220px;
      height: 220px;
      border-radius: 50%;
      background: radial-gradient(circle, rgba(102, 227, 143, 0.25), transparent 68%);
      pointer-events: none;
    }

    .badge {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      padding: 8px 12px;
      border-radius: 999px;
      border: 1px solid rgba(102, 227, 143, 0.30);
      background: rgba(102, 227, 143, 0.10);
      color: #dffff0;
      font-size: 13px;
      letter-spacing: 0.03em;
    }

    h1 {
      margin: 18px 0 10px;
      font-size: clamp(34px, 5vw, 52px);
      line-height: 0.98;
      letter-spacing: -0.04em;
    }

    .sub {
      max-width: 720px;
      margin: 0;
      color: var(--muted);
      line-height: 1.7;
      font-size: 15px;
    }

    .hero-side {
      padding: 22px;
      display: grid;
      gap: 12px;
      align-content: start;
    }

    .metric {
      padding: 16px 18px;
      border-radius: 18px;
      background: rgba(255, 255, 255, 0.03);
      border: 1px solid rgba(255, 255, 255, 0.05);
    }

    .metric-label {
      color: var(--muted);
      font-size: 12px;
      letter-spacing: 0.06em;
      text-transform: uppercase;
      margin-bottom: 8px;
    }

    .metric-value {
      font-size: 24px;
      font-weight: 700;
      letter-spacing: -0.03em;
    }

    .grid {
      display: grid;
      grid-template-columns: 1.25fr 0.95fr;
      gap: 18px;
    }

    .panel {
      padding: 22px;
      display: grid;
      gap: 18px;
    }

    .panel h2 {
      margin: 0;
      font-size: 18px;
      letter-spacing: -0.02em;
    }

    .section-note {
      margin: -8px 0 0;
      color: var(--muted);
      font-size: 14px;
      line-height: 1.65;
    }

    .form-grid {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 14px;
    }

    .form-grid-3 {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 14px;
    }

    .field {
      display: grid;
      gap: 8px;
    }

    label {
      font-size: 13px;
      color: var(--muted);
      letter-spacing: 0.02em;
    }

    input, textarea {
      width: 100%;
      border: 1px solid rgba(255, 255, 255, 0.08);
      background: rgba(0, 0, 0, 0.22);
      color: var(--text);
      border-radius: 14px;
      padding: 12px 14px;
      outline: none;
      transition: 180ms ease;
      font-size: 14px;
    }

    input:focus, textarea:focus {
      border-color: rgba(102, 227, 143, 0.55);
      box-shadow: 0 0 0 4px rgba(102, 227, 143, 0.10);
    }

    textarea {
      min-height: 88px;
      resize: vertical;
      font-family: "SF Mono", "Menlo", monospace;
      line-height: 1.5;
    }

    .actions {
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
    }

    button {
      border: 0;
      border-radius: 999px;
      padding: 12px 18px;
      cursor: pointer;
      font-weight: 700;
      letter-spacing: 0.01em;
      transition: transform 140ms ease, box-shadow 140ms ease, opacity 140ms ease;
    }

    button:hover { transform: translateY(-1px); }
    button:active { transform: translateY(0); }
    button:disabled { opacity: 0.45; cursor: not-allowed; transform: none; }

    .btn-primary {
      background: linear-gradient(135deg, #7cf3a4, #3cd976);
      color: #092111;
      box-shadow: 0 16px 34px rgba(60, 217, 118, 0.30);
    }

    .btn-secondary {
      background: rgba(255, 255, 255, 0.06);
      color: var(--text);
      border: 1px solid rgba(255, 255, 255, 0.08);
    }

    .btn-danger {
      background: rgba(255, 122, 122, 0.14);
      color: #ffd7d7;
      border: 1px solid rgba(255, 122, 122, 0.24);
    }

    .pill-row {
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
    }

    .pill {
      padding: 10px 12px;
      border-radius: 14px;
      background: rgba(255, 255, 255, 0.04);
      border: 1px solid rgba(255, 255, 255, 0.06);
      font-size: 13px;
      color: var(--muted);
    }

    .status-box {
      border-radius: 18px;
      padding: 16px 18px;
      background: rgba(0, 0, 0, 0.20);
      border: 1px solid rgba(255, 255, 255, 0.06);
      line-height: 1.75;
      font-size: 14px;
    }

    .status-row {
      display: flex;
      justify-content: space-between;
      gap: 12px;
      border-bottom: 1px dashed rgba(255, 255, 255, 0.06);
      padding: 7px 0;
    }

    .status-row:last-child {
      border-bottom: 0;
      padding-bottom: 0;
    }

    .status-row span:first-child {
      color: var(--muted);
    }

    .status-row span:last-child {
      text-align: right;
    }

    .logs {
      min-height: 260px;
      padding: 16px;
      border-radius: 18px;
      background: rgba(0, 0, 0, 0.30);
      border: 1px solid rgba(255, 255, 255, 0.06);
      font-family: "SF Mono", "Menlo", monospace;
      font-size: 12px;
      white-space: pre-wrap;
      overflow: auto;
      line-height: 1.6;
    }

    .warn {
      color: var(--warning);
    }

    .danger {
      color: var(--danger);
    }

    .ok {
      color: var(--accent);
    }

    .guide {
      display: grid;
      gap: 12px;
    }

    .guide-step {
      padding: 14px 16px;
      border-radius: 16px;
      background: rgba(255, 255, 255, 0.03);
      border: 1px solid rgba(255, 255, 255, 0.05);
      line-height: 1.7;
      font-size: 14px;
      color: var(--muted);
    }

    .guide-step strong {
      color: var(--text);
      display: block;
      margin-bottom: 4px;
      font-size: 15px;
    }

    .footer-note {
      margin-top: 18px;
      text-align: center;
      color: rgba(237, 249, 239, 0.65);
      font-size: 13px;
    }

    @media (max-width: 980px) {
      .hero,
      .grid,
      .form-grid,
      .form-grid-3 {
        grid-template-columns: 1fr;
      }

      .page {
        width: min(100vw - 20px, 1220px);
        margin-top: 10px;
      }
    }
  </style>
</head>
<body>
  <div class="page">
    <section class="hero">
      <div class="hero-main card">
        <div class="badge">本地单次点击 · 不读朋友圈 · 不调用微信 API</div>
        <h1>朋友圈抢车bot</h1>
        <p class="sub">
          这是一个仅在本地运行的半自动定时点击工具。你手动打开微信朋友圈评论窗口、手动输入评论内容，
          它只会在指定时间附近，对你预先校准好的固定坐标执行一次鼠标点击。支持 NTP 时间校准、普通网络延迟探测、
          dry-run 演练、正式运行前 YES 二次确认，以及本地网页可视化操作。
        </p>
      </div>
      <div class="hero-side card">
        <div class="metric">
          <div class="metric-label">校准后当前时间</div>
          <div class="metric-value" id="heroAdjustedTime">--:--:--.---</div>
        </div>
        <div class="metric">
          <div class="metric-label">NTP 偏移</div>
          <div class="metric-value" id="heroOffset">0 ms</div>
        </div>
        <div class="metric">
          <div class="metric-label">最近 RTT / 平均 RTT</div>
          <div class="metric-value" id="heroLatency">N/A</div>
        </div>
      </div>
    </section>

    <section class="grid">
      <div class="panel card">
        <div>
          <h2>运行配置</h2>
          <p class="section-note">目标时间是你希望评论尽量发出的时间；脚本会在 <code>target_time - send_delay_ms</code> 执行一次点击。</p>
        </div>

        <div class="form-grid">
          <div class="field">
            <label for="target_time">target_time</label>
            <input id="target_time" placeholder="18:00:05">
          </div>
          <div class="field">
            <label for="target_date">target_date（留空表示今天/明天自动推算）</label>
            <input id="target_date" placeholder="2026-05-20">
          </div>
        </div>

        <div class="form-grid-3">
          <div class="field">
            <label for="send_delay_ms">send_delay_ms</label>
            <input id="send_delay_ms" type="number" min="0" step="1">
          </div>
          <div class="field">
            <label for="latency_probe_host">latency_probe_host</label>
            <input id="latency_probe_host" placeholder="www.qq.com">
          </div>
          <div class="field">
            <label for="latency_probe_interval_sec">latency_probe_interval_sec</label>
            <input id="latency_probe_interval_sec" type="number" min="0.2" step="0.1">
          </div>
        </div>

        <div class="form-grid-3">
          <div class="field">
            <label for="click_confirm_countdown_sec">click_confirm_countdown_sec</label>
            <input id="click_confirm_countdown_sec" type="number" min="1" step="1">
          </div>
          <div class="field">
            <label for="dry_run">dry_run</label>
            <input id="dry_run" type="text" placeholder="true / false">
          </div>
          <div class="field">
            <label for="coords">点击坐标</label>
            <input id="coords" disabled placeholder="未校准">
          </div>
        </div>

        <div class="field">
          <label for="ntp_servers">ntp_servers（每行一个）</label>
          <textarea id="ntp_servers"></textarea>
        </div>

        <div class="actions">
          <button class="btn-primary" id="saveConfigBtn">保存配置</button>
          <button class="btn-secondary" id="refreshConfigBtn">重新读取</button>
          <button class="btn-secondary" id="syncTimeBtn">立即 NTP 校准</button>
          <button class="btn-secondary" id="probeBtn">单次延迟测试</button>
          <button class="btn-secondary" id="latencyToggleBtn">启动持续延迟测试</button>
        </div>

        <div class="pill-row">
          <div class="pill">RTT 只是普通 TCP 443 探测，不是微信朋友圈评论服务器 RTT</div>
          <div class="pill">脚本不会自动根据 RTT 改写 send_delay_ms，只做参考显示</div>
        </div>
      </div>

      <div class="panel card">
        <div>
          <h2>状态面板</h2>
          <p class="section-note">这里展示当前校准时间、目标时间、预计点击时间、剩余时间、延迟统计以及最近日志。</p>
        </div>

        <div class="status-box" id="statusBox">
          <div class="status-row"><span>系统时间</span><span id="systemTime">--</span></div>
          <div class="status-row"><span>NTP 校准时间</span><span id="adjustedTime">--</span></div>
          <div class="status-row"><span>NTP 偏移</span><span id="offsetMs">0 ms</span></div>
          <div class="status-row"><span>目标时间</span><span id="targetDisplay">--</span></div>
          <div class="status-row"><span>预计点击时间</span><span id="clickDisplay">--</span></div>
          <div class="status-row"><span>剩余时间</span><span id="remainingDisplay">--</span></div>
          <div class="status-row"><span>运行状态</span><span id="runStatus">idle</span></div>
          <div class="status-row"><span>dry_run</span><span id="dryRunDisplay">--</span></div>
          <div class="status-row"><span>点击坐标</span><span id="clickCoordsDisplay">--</span></div>
          <div class="status-row"><span>RTT（最近 / 平均 / 最小）</span><span id="latencyDisplay">--</span></div>
        </div>

        <div class="actions">
          <button class="btn-primary" id="calibrateBtn">安全校准坐标</button>
          <button class="btn-secondary" id="dryRunBtn">按当前配置执行 dry-run</button>
          <button class="btn-secondary" id="testDryRunBtn">功能测试（5 秒后 dry-run）</button>
          <button class="btn-danger" id="runBtn">正式运行</button>
          <button class="btn-danger" id="stopBtn">取消等待中的任务</button>
        </div>

        <div class="logs" id="logsBox">等待状态更新…</div>
      </div>
    </section>

    <section class="grid" style="margin-top:18px;">
      <div class="panel card">
        <div>
          <h2>操作指南</h2>
          <p class="section-note">推荐先全程 dry-run 校验，再改成正式运行。</p>
        </div>
        <div class="guide">
          <div class="guide-step"><strong>1. 先给权限</strong>macOS 打开“系统设置 → 隐私与安全性 → 辅助功能”，把当前终端或 Python 解释器加入允许列表。没有这个权限，校准和点击都会失败。</div>
          <div class="guide-step"><strong>2. 安全校准坐标</strong>先手动打开朋友圈评论窗口，但不要真的点发送。点击“安全校准坐标”后，把鼠标移到发送按钮中心，倒计时结束时后端只记录当前位置，不会执行点击。</div>
          <div class="guide-step"><strong>3. 校准时间和看 RTT</strong>点击“立即 NTP 校准”刷新本机时间偏移；再用“单次延迟测试”或“启动持续延迟测试”观察普通网络 RTT，用它作为 send_delay_ms 的经验参考。</div>
          <div class="guide-step"><strong>4. 先做 dry-run</strong>dry-run 模式下脚本不会真的点击，只会在计划时刻输出“DRY RUN: would click now”。你可以先用“功能测试（5 秒后 dry-run）”快速验证流程。</div>
          <div class="guide-step"><strong>5. 正式运行</strong>把 dry_run 设为 false，确认目标时间、坐标和提前量都正确，再点“正式运行”。页面会要求你手动输入 YES 才会开始等待。</div>
          <div class="guide-step"><strong>6. 调整提前量</strong>如果实际经验里评论总是比预期晚 200ms，可以把 send_delay_ms 增加 200；如果总是过早，再相应减小。这个参数只修正本地点击时机，不能保证微信服务器入库时刻绝对精确。</div>
        </div>
      </div>

      <div class="panel card">
        <div>
          <h2>边界说明</h2>
          <p class="section-note">网页和后端都遵守同一组安全边界。</p>
        </div>
        <div class="guide">
          <div class="guide-step"><strong>不会做的事</strong>不会读朋友圈内容，不调用微信 API，不做 Hook、逆向、抓包、协议模拟，不找联系人、不识别评论框、不移动窗口。</div>
          <div class="guide-step"><strong>真正做的事</strong>只使用本地时间校准、普通网络 RTT 探测、固定屏幕坐标记录，以及到点执行一次鼠标点击。</div>
          <div class="guide-step"><strong>为什么不能保证精确入库到 18:00:05</strong>本地点击只是发送动作的起点，后面还有微信客户端处理、系统调度、网络抖动、服务器排队和入库时刻，任何一个环节都会引入偏差。</div>
        </div>
      </div>
    </section>

    <div class="footer-note">本工具仅适合本地一次性半自动点击。建议先演练，再正式运行。</div>
  </div>

  <script>
    const state = {
      latencyRunning: false,
    };

    function formatMs(value) {
      if (value === null || value === undefined || Number.isNaN(Number(value))) return "N/A";
      return `${Number(value).toFixed(1)} ms`;
    }

    function escapeHtml(text) {
      return String(text)
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;");
    }

    async function api(path, options = {}) {
      const response = await fetch(path, {
        headers: { "Content-Type": "application/json" },
        ...options,
      });
      const text = await response.text();
      let data = {};
      if (text) {
        try {
          data = JSON.parse(text);
        } catch (err) {
          throw new Error(`无法解析响应: ${text}`);
        }
      }
      if (!response.ok) {
        throw new Error(data.error || `请求失败: ${response.status}`);
      }
      return data;
    }

    function collectConfigFromForm() {
      return {
        target_time: document.getElementById("target_time").value.trim(),
        target_date: document.getElementById("target_date").value.trim() || null,
        send_delay_ms: Number(document.getElementById("send_delay_ms").value),
        latency_probe_host: document.getElementById("latency_probe_host").value.trim(),
        latency_probe_interval_sec: Number(document.getElementById("latency_probe_interval_sec").value),
        click_confirm_countdown_sec: Number(document.getElementById("click_confirm_countdown_sec").value),
        dry_run: String(document.getElementById("dry_run").value).trim().toLowerCase() === "true",
        ntp_servers: document.getElementById("ntp_servers").value
          .split("\\n")
          .map(item => item.trim())
          .filter(Boolean),
      };
    }

    function applyConfig(config) {
      document.getElementById("target_time").value = config.target_time ?? "";
      document.getElementById("target_date").value = config.target_date ?? "";
      document.getElementById("send_delay_ms").value = config.send_delay_ms ?? 0;
      document.getElementById("latency_probe_host").value = config.latency_probe_host ?? "";
      document.getElementById("latency_probe_interval_sec").value = config.latency_probe_interval_sec ?? 1;
      document.getElementById("click_confirm_countdown_sec").value = config.click_confirm_countdown_sec ?? 5;
      document.getElementById("dry_run").value = String(Boolean(config.dry_run));
      document.getElementById("ntp_servers").value = (config.ntp_servers || []).join("\\n");

      const cx = config.click_x;
      const cy = config.click_y;
      document.getElementById("coords").value = (cx !== null && cy !== null) ? `${cx}, ${cy}` : "未校准";
    }

    function renderLogs(logs) {
      const logBox = document.getElementById("logsBox");
      if (!Array.isArray(logs) || logs.length === 0) {
        logBox.textContent = "暂无日志";
        return;
      }
      logBox.innerHTML = logs.map(item => escapeHtml(item)).join("\\n");
      logBox.scrollTop = logBox.scrollHeight;
    }

    function renderStatus(snapshot) {
      const clock = snapshot.clock || {};
      const config = snapshot.config || {};
      const latency = snapshot.latency || {};
      const run = snapshot.run || {};

      document.getElementById("systemTime").textContent = clock.system_time || "--";
      document.getElementById("adjustedTime").textContent = clock.adjusted_time || "--";
      document.getElementById("offsetMs").textContent = formatMs(clock.offset_ms);
      document.getElementById("targetDisplay").textContent = run.target_time || "--";
      document.getElementById("clickDisplay").textContent = run.planned_click_time || "--";
      document.getElementById("remainingDisplay").textContent = run.remaining_ms === null || run.remaining_ms === undefined
        ? "--"
        : `${(run.remaining_ms / 1000).toFixed(3)} s`;
      document.getElementById("runStatus").textContent = run.status || "idle";
      document.getElementById("dryRunDisplay").textContent = String(run.dry_run ?? config.dry_run ?? "--");
      document.getElementById("clickCoordsDisplay").textContent = (config.click_x !== null && config.click_y !== null)
        ? `${config.click_x}, ${config.click_y}`
        : "未校准";
      document.getElementById("latencyDisplay").textContent =
        `${formatMs(latency.latest_ms)} / ${formatMs(latency.avg_ms)} / ${formatMs(latency.min_ms)}`;

      document.getElementById("heroAdjustedTime").textContent = clock.adjusted_time || "--";
      document.getElementById("heroOffset").textContent = formatMs(clock.offset_ms);
      document.getElementById("heroLatency").textContent =
        `${formatMs(latency.latest_ms)} / ${formatMs(latency.avg_ms)}`;

      renderLogs(run.logs || snapshot.logs || []);
    }

    async function refreshStatus() {
      try {
        const snapshot = await api("/api/status");
        state.latencyRunning = Boolean(snapshot.latency?.running);
        document.getElementById("latencyToggleBtn").textContent = state.latencyRunning
          ? "停止持续延迟测试"
          : "启动持续延迟测试";
        renderStatus(snapshot);
      } catch (err) {
        document.getElementById("logsBox").textContent = `状态获取失败: ${err.message}`;
      }
    }

    async function loadConfig() {
      const data = await api("/api/config");
      applyConfig(data.config);
      return data;
    }

    document.getElementById("saveConfigBtn").addEventListener("click", async () => {
      try {
        const current = await api("/api/config");
        const formConfig = collectConfigFromForm();
        const nextConfig = {
          ...current.config,
          ...formConfig,
        };
        await api("/api/config", {
          method: "POST",
          body: JSON.stringify({ config: nextConfig }),
        });
        await refreshStatus();
        alert("配置已保存到 config.json");
      } catch (err) {
        alert(err.message);
      }
    });

    document.getElementById("refreshConfigBtn").addEventListener("click", async () => {
      try {
        await loadConfig();
        await refreshStatus();
      } catch (err) {
        alert(err.message);
      }
    });

    document.getElementById("syncTimeBtn").addEventListener("click", async () => {
      try {
        await api("/api/time-sync", { method: "POST", body: "{}" });
        await refreshStatus();
      } catch (err) {
        alert(err.message);
      }
    });

    document.getElementById("probeBtn").addEventListener("click", async () => {
      try {
        await api("/api/latency/probe", { method: "POST", body: "{}" });
        await refreshStatus();
      } catch (err) {
        alert(err.message);
      }
    });

    document.getElementById("latencyToggleBtn").addEventListener("click", async () => {
      try {
        const path = state.latencyRunning ? "/api/latency/stop" : "/api/latency/start";
        await api(path, { method: "POST", body: "{}" });
        await refreshStatus();
      } catch (err) {
        alert(err.message);
      }
    });

    document.getElementById("calibrateBtn").addEventListener("click", async () => {
      try {
        const secs = Number(document.getElementById("click_confirm_countdown_sec").value) || 5;
        const ok = confirm(
          `请先把微信评论窗口打开，并准备把鼠标移到发送按钮中心。\\n` +
          `点击确定后，后端会倒计时 ${secs} 秒并记录当前鼠标坐标，不会执行点击。`
        );
        if (!ok) return;

        const result = await api("/api/calibrate", {
          method: "POST",
          body: JSON.stringify({ countdown_sec: secs }),
        });

        const save = confirm(`记录到坐标: ${result.click_x}, ${result.click_y}\\n是否保存到 config.json？`);
        if (save) {
          const current = await api("/api/config");
          const nextConfig = {
            ...current.config,
            click_x: result.click_x,
            click_y: result.click_y,
            click_confirm_countdown_sec: secs,
          };
          await api("/api/config", {
            method: "POST",
            body: JSON.stringify({ config: nextConfig }),
          });
          await loadConfig();
          await refreshStatus();
        }
      } catch (err) {
        alert(err.message);
      }
    });

    document.getElementById("dryRunBtn").addEventListener("click", async () => {
      try {
        const formConfig = collectConfigFromForm();
        await api("/api/run", {
          method: "POST",
          body: JSON.stringify({
            dry_run: true,
            target_time: formConfig.target_time,
            target_date: formConfig.target_date,
            send_delay_ms: formConfig.send_delay_ms,
          }),
        });
        await refreshStatus();
      } catch (err) {
        alert(err.message);
      }
    });

    document.getElementById("testDryRunBtn").addEventListener("click", async () => {
      try {
        await api("/api/test-dry-run", {
          method: "POST",
          body: "{}",
        });
        await refreshStatus();
      } catch (err) {
        alert(err.message);
      }
    });

    document.getElementById("runBtn").addEventListener("click", async () => {
      try {
        const formConfig = collectConfigFromForm();
        const confirmText = prompt("正式运行前请输入 YES 确认：");
        if (confirmText !== "YES") {
          alert("未输入 YES，已取消。");
          return;
        }
        await api("/api/run", {
          method: "POST",
          body: JSON.stringify({
            dry_run: false,
            target_time: formConfig.target_time,
            target_date: formConfig.target_date,
            send_delay_ms: formConfig.send_delay_ms,
            confirm_text: confirmText,
          }),
        });
        await refreshStatus();
      } catch (err) {
        alert(err.message);
      }
    });

    document.getElementById("stopBtn").addEventListener("click", async () => {
      try {
        await api("/api/run/stop", {
          method: "POST",
          body: "{}",
        });
        await refreshStatus();
      } catch (err) {
        alert(err.message);
      }
    });

    async function bootstrap() {
      await loadConfig();
      await refreshStatus();
      setInterval(refreshStatus, 500);
    }

    bootstrap().catch(err => {
      document.getElementById("logsBox").textContent = `初始化失败: ${err.message}`;
    });
  </script>
</body>
</html>
"""


class AppError(Exception):
    """Custom application error."""


def fmt_dt(dt_value: Optional[datetime]) -> Optional[str]:
    if dt_value is None:
        return None
    return dt_value.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def fmt_ms(value: Optional[float]) -> Optional[float]:
    if value is None:
        return None
    return round(float(value), 3)


def coerce_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "on"}:
        return True
    if text in {"0", "false", "no", "n", "off"}:
        return False
    raise AppError(f"无法解析布尔值: {value!r}")


def ensure_pyautogui() -> Any:
    if pyautogui is None:
        raise AppError(
            "pyautogui 未安装或导入失败。请先执行: python3 -m pip install pyautogui"
        )
    return pyautogui


def parse_target_time(value: str) -> dt_time:
    text = value.strip()
    for pattern in ("%H:%M:%S", "%H:%M"):
        try:
            return datetime.strptime(text, pattern).time()
        except ValueError:
            continue
    raise AppError("target_time 格式必须是 HH:MM:SS 或 HH:MM")


def parse_target_date(value: Optional[str]) -> Optional[date]:
    if value in (None, "", "null"):
        return None
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise AppError("target_date 必须是 YYYY-MM-DD 或 null") from exc


def clamp_interval(value: float) -> float:
    if value <= 0:
        raise AppError("latency_probe_interval_sec 必须大于 0")
    return value


def play_warning_sound() -> None:
    try:
        if os.path.exists(WARNING_SOUND):
            subprocess.Popen(
                ["afplay", WARNING_SOUND],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        else:
            print("\a", end="", flush=True)
    except Exception:
        print("\a", end="", flush=True)


def now_local() -> datetime:
    return datetime.now().astimezone()


def make_run_id() -> str:
    return f"run-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"


def short_run_id(run_id: str) -> str:
    return run_id[-8:] if run_id else ""


def percentile(values: list[float], ratio: float) -> Optional[float]:
    if not values:
        return None
    if len(values) == 1:
        return values[0]
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(round((len(ordered) - 1) * ratio))))
    return ordered[index]


def run_text_command(argv: list[str], timeout: float = 2.0) -> str:
    try:
        completed = subprocess.run(
            argv,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
        )
    except Exception:
        return ""
    return (completed.stdout or completed.stderr or "").strip()


def get_default_interface() -> Optional[str]:
    output = run_text_command(["route", "-n", "get", "default"], timeout=1.5)
    for line in output.splitlines():
        text = line.strip()
        if text.startswith("interface:"):
            return text.split(":", 1)[1].strip() or None
    return None


def get_wifi_ssid(interface: Optional[str]) -> Optional[str]:
    if not interface:
        return None
    output = run_text_command(["networksetup", "-getairportnetwork", interface], timeout=1.5)
    if "Current Wi-Fi Network:" in output:
        return output.split("Current Wi-Fi Network:", 1)[1].strip() or None
    return None


def get_network_environment(latency_probe_host: str) -> Dict[str, Any]:
    interface = get_default_interface()
    ssid = get_wifi_ssid(interface)
    network_kind = "wifi" if ssid else ("unknown" if not interface else "wired_or_other")
    signature = f"{network_kind}|iface={interface or 'unknown'}|ssid={ssid or 'none'}|probe={latency_probe_host}"
    return {
        "signature": signature,
        "interface": interface,
        "ssid": ssid,
        "network_kind": network_kind,
        "latency_probe_host": latency_probe_host,
        "captured_at": fmt_dt(now_local()),
    }


def evaluate_network_health(latency: Dict[str, Any]) -> Dict[str, Any]:
    sample_count = int(latency.get("sample_count") or 0)
    avg_ms = latency.get("avg_ms")
    p90_ms = latency.get("p90_ms")
    stdev_ms = latency.get("stdev_ms")
    latest_ms = latency.get("latest_ms")
    if sample_count < 10 or avg_ms is None or p90_ms is None or stdev_ms is None:
        return {
            "level": "unknown",
            "ok_to_rush": None,
            "reason": "RTT 样本不足，建议先让持续延迟测试跑 30 秒以上。",
        }

    avg = float(avg_ms)
    p90 = float(p90_ms)
    stdev = float(stdev_ms)
    latest = float(latest_ms) if latest_ms is not None else avg
    jitter_gap = p90 - avg

    if stdev >= 80 or jitter_gap >= 160 or latest >= avg + 220:
        return {
            "level": "unstable",
            "ok_to_rush": False,
            "reason": "网络抖动偏大，当前不适合冲点；建议换更稳定网络或等待抖动下降。",
        }
    if stdev >= 35 or jitter_gap >= 80 or latest >= avg + 120:
        return {
            "level": "watch",
            "ok_to_rush": True,
            "reason": "网络有一定抖动，可以冲但不建议只根据单次结果大幅调 delay。",
        }
    return {
        "level": "good",
        "ok_to_rush": True,
        "reason": "网络探测相对稳定。",
    }


def find_wechat_pids() -> list[int]:
    output = run_text_command(["pgrep", "-f", "WeChat"], timeout=1.5)
    pids: list[int] = []
    for line in output.splitlines():
        try:
            pid = int(line.strip())
        except ValueError:
            continue
        if pid != os.getpid():
            pids.append(pid)
    return sorted(set(pids))


def snapshot_wechat_connections() -> Dict[str, Any]:
    pids = find_wechat_pids()
    if not pids:
        return {
            "available": False,
            "reason": "没有找到 WeChat 进程",
            "captured_at": fmt_dt(now_local()),
            "pids": [],
            "connections": [],
            "connection_count": 0,
        }

    connections: list[Dict[str, Any]] = []
    for pid in pids[:8]:
        output = run_text_command(["lsof", "-nP", "-a", "-p", str(pid), "-iTCP"], timeout=2.0)
        for line in output.splitlines()[1:]:
            parts = line.split()
            if len(parts) < 9:
                continue
            endpoint = parts[8]
            state = ""
            if len(parts) > 9:
                state = " ".join(parts[9:]).strip("()")
            connections.append(
                {
                    "pid": pid,
                    "process": parts[0],
                    "local_remote": endpoint,
                    "state": state,
                }
            )

    unique_endpoints = sorted({item["local_remote"] for item in connections})
    return {
        "available": True,
        "captured_at": fmt_dt(now_local()),
        "pids": pids,
        "connections": connections[:100],
        "connection_count": len(connections),
        "unique_endpoint_count": len(unique_endpoints),
        "unique_endpoints": unique_endpoints[:50],
        "note": "这是 WeChat 进程 TCP 连接元数据，不包含聊天内容，也不能单独证明某条评论请求。",
    }


def compare_wechat_connections(before: Dict[str, Any], after: Dict[str, Any]) -> Dict[str, Any]:
    before_set = set(before.get("unique_endpoints") or [])
    after_set = set(after.get("unique_endpoints") or [])
    return {
        "before": before,
        "after": after,
        "new_endpoints": sorted(after_set - before_set),
        "closed_endpoints": sorted(before_set - after_set),
        "connection_count_delta": int(after.get("connection_count") or 0)
        - int(before.get("connection_count") or 0),
        "note": "连接变化只能作为客户端侧活动参考；微信通常复用长连接，所以没有新增连接也不代表没有发送。",
    }


@dataclass
class AppConfig:
    target_time: str = "18:00:05"
    target_date: Optional[str] = None
    send_delay_ms: int = 120
    ntp_servers: list[str] = field(
        default_factory=lambda: ["time.apple.com", "pool.ntp.org", "time.google.com"]
    )
    latency_probe_host: str = "www.qq.com"
    latency_probe_interval_sec: float = 1.0
    click_confirm_countdown_sec: int = 5
    dry_run: bool = True
    click_x: Optional[int] = None
    click_y: Optional[int] = None

    @classmethod
    def from_mapping(cls, raw: Dict[str, Any]) -> "AppConfig":
        merged = dict(DEFAULT_CONFIG)
        merged.update(raw or {})
        target_time = str(merged["target_time"]).strip()
        parse_target_time(target_time)
        target_date = parse_target_date(merged.get("target_date"))
        send_delay_ms = int(merged["send_delay_ms"])
        if send_delay_ms < 0:
            raise AppError("send_delay_ms 不能小于 0")
        ntp_servers = [str(item).strip() for item in merged["ntp_servers"] if str(item).strip()]
        if not ntp_servers:
            raise AppError("ntp_servers 不能为空")
        latency_probe_host = str(merged["latency_probe_host"]).strip()
        if not latency_probe_host:
            raise AppError("latency_probe_host 不能为空")
        latency_probe_interval_sec = clamp_interval(float(merged["latency_probe_interval_sec"]))
        click_confirm_countdown_sec = int(merged["click_confirm_countdown_sec"])
        if click_confirm_countdown_sec < 1:
            raise AppError("click_confirm_countdown_sec 必须大于等于 1")
        dry_run = coerce_bool(merged["dry_run"])
        click_x = merged.get("click_x")
        click_y = merged.get("click_y")
        if click_x is not None:
            click_x = int(click_x)
        if click_y is not None:
            click_y = int(click_y)
        return cls(
            target_time=target_time,
            target_date=target_date.isoformat() if target_date else None,
            send_delay_ms=send_delay_ms,
            ntp_servers=ntp_servers,
            latency_probe_host=latency_probe_host,
            latency_probe_interval_sec=latency_probe_interval_sec,
            click_confirm_countdown_sec=click_confirm_countdown_sec,
            dry_run=dry_run,
            click_x=click_x,
            click_y=click_y,
        )

    def to_json_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def with_overrides(self, **overrides: Any) -> "AppConfig":
        next_data = self.to_json_dict()
        for key, value in overrides.items():
            if value is not None:
                next_data[key] = value
        return AppConfig.from_mapping(next_data)

    def require_click_coordinates(self) -> tuple[int, int]:
        if self.click_x is None or self.click_y is None:
            raise AppError("未配置 click_x/click_y，请先执行坐标校准")
        return self.click_x, self.click_y


class ConfigStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()

    def ensure_exists(self) -> None:
        with self._lock:
            if self.path.exists():
                return
            self.path.write_text(
                json.dumps(DEFAULT_CONFIG, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

    def load(self) -> AppConfig:
        self.ensure_exists()
        with self._lock:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        return AppConfig.from_mapping(raw)

    def save(self, config: AppConfig) -> None:
        with self._lock:
            self.path.write_text(
                json.dumps(config.to_json_dict(), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )


@dataclass
class ClockStatus:
    offset_seconds: float = 0.0
    source: str = "system"
    server: Optional[str] = None
    synced_at: datetime = field(default_factory=now_local)
    adjusted_base_timestamp: float = field(default_factory=time.time)
    monotonic_base: float = field(default_factory=time.monotonic)
    errors: list[str] = field(default_factory=list)

    def adjusted_timestamp(self) -> float:
        return self.adjusted_base_timestamp + (time.monotonic() - self.monotonic_base)

    def adjusted_now(self) -> datetime:
        return datetime.fromtimestamp(self.adjusted_timestamp(), tz=LOCAL_TZ)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "server": self.server,
            "offset_ms": fmt_ms(self.offset_seconds * 1000),
            "system_time": fmt_dt(now_local()),
            "adjusted_time": fmt_dt(self.adjusted_now()),
            "synced_at": fmt_dt(self.synced_at),
            "errors": list(self.errors),
        }


def build_clock(offset_seconds: float, source: str, server: Optional[str], errors: list[str]) -> ClockStatus:
    adjusted_base_timestamp = time.time() + offset_seconds
    return ClockStatus(
        offset_seconds=offset_seconds,
        source=source,
        server=server,
        synced_at=now_local(),
        adjusted_base_timestamp=adjusted_base_timestamp,
        monotonic_base=time.monotonic(),
        errors=errors,
    )


def sync_ntp_clock(ntp_servers: list[str]) -> ClockStatus:
    errors: list[str] = []
    if ntplib is None:
        errors.append("ntplib 未安装，已回退到系统本地时间")
        return build_clock(0.0, "system-fallback", None, errors)

    client = ntplib.NTPClient()
    successes: list[tuple[str, float, float]] = []
    for server in ntp_servers:
        try:
            response = client.request(server, version=3, timeout=1.2)
            successes.append((server, float(response.offset), float(response.delay)))
        except Exception as exc:
            errors.append(f"{server}: {exc}")

    if not successes:
        errors.append("所有 NTP 服务器都失败，已回退到系统本地时间")
        return build_clock(0.0, "system-fallback", None, errors)

    offsets = [item[1] for item in successes]
    median_offset = statistics.median(offsets)
    best_server, _, _ = min(
        successes,
        key=lambda item: abs(item[1] - median_offset) + item[2],
    )
    return build_clock(median_offset, "ntp", best_server, errors)


@dataclass
class LatencySnapshot:
    host: str
    interval_sec: float
    running: bool = False
    latest_ms: Optional[float] = None
    avg_ms: Optional[float] = None
    min_ms: Optional[float] = None
    max_ms: Optional[float] = None
    p50_ms: Optional[float] = None
    p90_ms: Optional[float] = None
    stdev_ms: Optional[float] = None
    recent_avg_ms: Optional[float] = None
    sample_count: int = 0
    last_error: Optional[str] = None
    last_probe_at: Optional[datetime] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "host": self.host,
            "interval_sec": self.interval_sec,
            "running": self.running,
            "latest_ms": fmt_ms(self.latest_ms),
            "avg_ms": fmt_ms(self.avg_ms),
            "min_ms": fmt_ms(self.min_ms),
            "max_ms": fmt_ms(self.max_ms),
            "p50_ms": fmt_ms(self.p50_ms),
            "p90_ms": fmt_ms(self.p90_ms),
            "stdev_ms": fmt_ms(self.stdev_ms),
            "recent_avg_ms": fmt_ms(self.recent_avg_ms),
            "sample_count": self.sample_count,
            "last_error": self.last_error,
            "last_probe_at": fmt_dt(self.last_probe_at),
        }


class LatencyProber:
    def __init__(self, host: str, interval_sec: float) -> None:
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._snapshot = LatencySnapshot(host=host, interval_sec=interval_sec)
        self._samples: list[float] = []
        self._recent_samples: Deque[float] = deque(maxlen=120)

    def reconfigure(self, host: str, interval_sec: float) -> None:
        with self._lock:
            host_changed = host != self._snapshot.host
            self._snapshot.host = host
            self._snapshot.interval_sec = interval_sec
            if host_changed:
                self._samples.clear()
                self._recent_samples.clear()
                self._snapshot.latest_ms = None
                self._snapshot.avg_ms = None
                self._snapshot.min_ms = None
                self._snapshot.max_ms = None
                self._snapshot.p50_ms = None
                self._snapshot.p90_ms = None
                self._snapshot.stdev_ms = None
                self._snapshot.recent_avg_ms = None
                self._snapshot.sample_count = 0
                self._snapshot.last_error = None
        if self.is_running():
            self.stop()
            self.start()

    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            data = self._snapshot.as_dict()
        return data

    def _probe_once_inner(self, host: str) -> float:
        start = time.perf_counter()
        with socket.create_connection((host, 443), timeout=2.0) as sock:
            sock.settimeout(2.0)
        return (time.perf_counter() - start) * 1000

    def probe_once(self) -> Dict[str, Any]:
        with self._lock:
            host = self._snapshot.host
        try:
            rtt = self._probe_once_inner(host)
        except Exception as exc:
            with self._lock:
                self._snapshot.last_error = str(exc)
                self._snapshot.last_probe_at = now_local()
            return self.snapshot()

        with self._lock:
            self._samples.append(rtt)
            self._recent_samples.append(rtt)
            self._snapshot.latest_ms = rtt
            self._snapshot.avg_ms = statistics.mean(self._samples)
            self._snapshot.min_ms = min(self._samples)
            self._snapshot.max_ms = max(self._samples)
            self._snapshot.p50_ms = percentile(self._samples, 0.50)
            self._snapshot.p90_ms = percentile(self._samples, 0.90)
            self._snapshot.stdev_ms = statistics.pstdev(self._samples) if len(self._samples) > 1 else 0.0
            self._snapshot.recent_avg_ms = statistics.mean(self._recent_samples)
            self._snapshot.sample_count = len(self._samples)
            self._snapshot.last_error = None
            self._snapshot.last_probe_at = now_local()
        return self.snapshot()

    def _loop(self) -> None:
        with self._lock:
            self._snapshot.running = True
        self.probe_once()
        while not self._stop_event.wait(self._snapshot.interval_sec):
            self.probe_once()
        with self._lock:
            self._snapshot.running = False

    def start(self) -> None:
        if self.is_running():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="latency-prober")
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=1.0)
        with self._lock:
            self._snapshot.running = False


@dataclass
class RunState:
    run_id: Optional[str] = None
    status: str = "idle"
    dry_run: bool = True
    target_time: Optional[str] = None
    planned_click_time: Optional[str] = None
    current_adjusted_time: Optional[str] = None
    remaining_ms: Optional[float] = None
    actual_click_time: Optional[str] = None
    click_error_ms: Optional[float] = None
    click_call_ms: Optional[float] = None
    click_coords: Optional[str] = None
    message: Optional[str] = None
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    logs: list[str] = field(default_factory=list)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "run_id": self.run_id,
            "status": self.status,
            "dry_run": self.dry_run,
            "target_time": self.target_time,
            "planned_click_time": self.planned_click_time,
            "current_adjusted_time": self.current_adjusted_time,
            "remaining_ms": fmt_ms(self.remaining_ms),
            "actual_click_time": self.actual_click_time,
            "click_error_ms": fmt_ms(self.click_error_ms),
            "click_call_ms": fmt_ms(self.click_call_ms),
            "click_coords": self.click_coords,
            "message": self.message,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "logs": list(self.logs),
        }


def resolve_target_datetime(clock: ClockStatus, config: AppConfig) -> datetime:
    target_clock_now = clock.adjusted_now()
    target_clock_time = parse_target_time(config.target_time)
    explicit_date = parse_target_date(config.target_date)

    if explicit_date is None:
        candidate = datetime.combine(target_clock_now.date(), target_clock_time, tzinfo=LOCAL_TZ)
        if candidate <= target_clock_now:
            candidate += timedelta(days=1)
        return candidate

    target_dt = datetime.combine(explicit_date, target_clock_time, tzinfo=LOCAL_TZ)
    if target_dt <= target_clock_now:
        raise AppError("target_date + target_time 已经过期，请改成未来时间")
    return target_dt


def calibrate_click_position(countdown_sec: int, printer=print) -> tuple[int, int]:
    gui = ensure_pyautogui()
    printer("请把鼠标移动到微信“发送”按钮正中央。")
    for remaining in range(countdown_sec, 0, -1):
        printer(f"  倒计时 {remaining} 秒...")
        time.sleep(1)
    x, y = gui.position()
    printer(f"已记录坐标: x={x}, y={y}")
    return int(x), int(y)


class RunHistoryStore:
    def __init__(self, path: Path, max_records: int = 500) -> None:
        self.path = path
        self.max_records = max_records
        self._lock = threading.Lock()

    def _ensure_exists_locked(self) -> None:
        if self.path.exists():
            return
        self.path.write_text('{"records": []}\n', encoding="utf-8")

    def _load_records_locked(self) -> list[Dict[str, Any]]:
        self._ensure_exists_locked()
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        records = raw.get("records", [])
        return records if isinstance(records, list) else []

    def _save_records_locked(self, records: list[Dict[str, Any]]) -> None:
        payload = {"records": records[-self.max_records :]}
        self.path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    def append_record(self, record: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            records = self._load_records_locked()
            records.append(record)
            self._save_records_locked(records)
        return record

    def record_feedback(
        self,
        *,
        run_id: str,
        observed_delta_ms: float,
        notes: Optional[str],
    ) -> Dict[str, Any]:
        with self._lock:
            records = self._load_records_locked()
            for record in records:
                if record.get("run_id") != run_id:
                    continue
                feedback = {
                    "observed_delta_ms": round(float(observed_delta_ms), 3),
                    "notes": (notes or "").strip(),
                    "recorded_at": fmt_dt(now_local()),
                    "direction": "late"
                    if observed_delta_ms > 0
                    else ("early" if observed_delta_ms < 0 else "on_time"),
                }
                record["feedback"] = feedback
                self._save_records_locked(records)
                return record
        raise AppError(f"找不到 run_id={run_id} 对应的历史记录")

    def records(self) -> list[Dict[str, Any]]:
        with self._lock:
            return self._load_records_locked()

    def _summarize_record(self, record: Dict[str, Any]) -> Dict[str, Any]:
        latency = record.get("latency_snapshot_at_start") or {}
        clock = record.get("clock_snapshot_at_start") or {}
        config = record.get("config_snapshot") or {}
        network_environment = record.get("network_environment") or {}
        network_health = record.get("network_health_at_start") or {}
        wechat_observation = record.get("wechat_observation") or {}
        return {
            "run_id": record.get("run_id"),
            "run_short_id": short_run_id(str(record.get("run_id", ""))),
            "status": record.get("status"),
            "dry_run": record.get("dry_run"),
            "started_at": record.get("started_at"),
            "finished_at": record.get("finished_at"),
            "target_time": record.get("target_time"),
            "planned_click_time": record.get("planned_click_time"),
            "actual_click_time": record.get("actual_click_time"),
            "click_error_ms": record.get("click_error_ms"),
            "click_call_ms": record.get("click_call_ms"),
            "click_coords": record.get("click_coords"),
            "message": record.get("message"),
            "send_delay_ms": config.get("send_delay_ms"),
            "offset_ms": clock.get("offset_ms"),
            "latency_latest_ms": latency.get("latest_ms"),
            "latency_avg_ms": latency.get("avg_ms"),
            "latency_p90_ms": latency.get("p90_ms"),
            "latency_stdev_ms": latency.get("stdev_ms"),
            "network_environment": network_environment,
            "network_health": network_health,
            "wechat_observation_summary": {
                "available": bool((wechat_observation.get("before") or {}).get("available"))
                or bool((wechat_observation.get("after") or {}).get("available")),
                "connection_count_delta": wechat_observation.get("connection_count_delta"),
                "new_endpoint_count": len(wechat_observation.get("new_endpoints") or []),
                "closed_endpoint_count": len(wechat_observation.get("closed_endpoints") or []),
                "note": wechat_observation.get("note"),
            }
            if wechat_observation
            else None,
            "feedback": record.get("feedback"),
            "logs_tail": list((record.get("logs") or [])[-4:]),
        }

    def recommendation(
        self,
        current_send_delay_ms: int,
        environment_signature: Optional[str] = None,
    ) -> Dict[str, Any]:
        records = self.records()
        feedback_records = [
            record
            for record in records
            if not record.get("dry_run")
            and isinstance(record.get("feedback"), dict)
            and record["feedback"].get("observed_delta_ms") is not None
        ]
        environment_feedback_records = [
            record
            for record in feedback_records
            if environment_signature
            and (record.get("network_environment") or {}).get("signature") == environment_signature
        ]
        source_records = environment_feedback_records if environment_feedback_records else feedback_records
        recent_feedback_records = source_records[-10:]
        deltas = [
            float(record["feedback"]["observed_delta_ms"])
            for record in recent_feedback_records
        ]
        pending_feedback_run_id = next(
            (
                record.get("run_id")
                for record in reversed(records)
                if not record.get("dry_run")
                and record.get("status") == "finished"
                and not record.get("feedback")
            ),
            None,
        )
        latest_real_run_id = next(
            (
                record.get("run_id")
                for record in reversed(records)
                if not record.get("dry_run")
            ),
            None,
        )
        if not deltas:
            return {
                "has_recommendation": False,
                "recommended_send_delay_ms": current_send_delay_ms,
                "recommended_adjustment_ms": 0,
                "median_observed_delta_ms": None,
                "avg_observed_delta_ms": None,
                "feedback_count": 0,
                "environment_feedback_count": len(environment_feedback_records),
                "global_feedback_count": len(feedback_records),
                "recommendation_scope": "environment"
                if environment_feedback_records
                else "global",
                "environment_signature": environment_signature,
                "confidence": "low",
                "note": "还没有正式运行后的人工反馈。先跑几次，再把‘实际比目标晚/早多少 ms’回填进来。",
                "pending_feedback_run_id": pending_feedback_run_id,
                "latest_real_run_id": latest_real_run_id,
            }

        median_delta = statistics.median(deltas)
        avg_delta = statistics.mean(deltas)
        stdev_delta = statistics.pstdev(deltas) if len(deltas) > 1 else 0.0
        recommended_adjustment = int(round(median_delta))
        recommended_send_delay = max(0, int(round(current_send_delay_ms + recommended_adjustment)))

        if len(deltas) >= 5 and stdev_delta <= 80:
            confidence = "high"
        elif len(deltas) >= 3 and stdev_delta <= 180:
            confidence = "medium"
        else:
            confidence = "low"

        return {
            "has_recommendation": True,
            "recommended_send_delay_ms": recommended_send_delay,
            "recommended_adjustment_ms": recommended_adjustment,
            "median_observed_delta_ms": round(median_delta, 3),
            "avg_observed_delta_ms": round(avg_delta, 3),
            "stdev_observed_delta_ms": round(stdev_delta, 3),
            "feedback_count": len(deltas),
            "environment_feedback_count": len(environment_feedback_records),
            "global_feedback_count": len(feedback_records),
            "recommendation_scope": "environment"
            if environment_feedback_records
            else "global",
            "environment_signature": environment_signature,
            "confidence": confidence,
            "note": "正数表示你观察到结果偏晚，需要把 send_delay_ms 再加大；负数表示偏早，需要减小。",
            "pending_feedback_run_id": pending_feedback_run_id,
            "latest_real_run_id": latest_real_run_id,
        }

    def history_snapshot(
        self,
        current_send_delay_ms: int,
        environment_signature: Optional[str] = None,
        limit: int = 20,
    ) -> Dict[str, Any]:
        records = self.records()
        summarized = [self._summarize_record(record) for record in records[-limit:]]
        summarized.reverse()
        return {
            "recent_runs": summarized,
            "recommendation": self.recommendation(current_send_delay_ms, environment_signature),
            "history_file": str(self.path),
            "total_count": len(records),
        }

    def export_payload(
        self,
        current_send_delay_ms: int,
        environment_signature: Optional[str] = None,
    ) -> Dict[str, Any]:
        records = self.records()
        return {
            "records": records,
            "recommendation": self.recommendation(current_send_delay_ms, environment_signature),
            "history_file": str(self.path),
            "exported_at": fmt_dt(now_local()),
        }


class ClickRunner:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state = RunState()
        self._logs: Deque[str] = deque(maxlen=200)
        self._thread: Optional[threading.Thread] = None
        self._cancel_event = threading.Event()
        self._active_record_meta: Dict[str, Any] = {}
        self._on_finished = None

    def _log(self, message: str) -> None:
        line = f"[{fmt_dt(now_local())}] {message}"
        with self._lock:
            self._logs.append(line)
            self._state.logs = list(self._logs)

    def _emit_finished_record(self, record: Dict[str, Any]) -> None:
        callback = self._on_finished
        if callback is None:
            return
        try:
            callback(record)
        except Exception:
            traceback.print_exc()

    def _build_record(self) -> Dict[str, Any]:
        with self._lock:
            record = dict(self._active_record_meta)
            state_dict = self._state.as_dict()
            record.update(
                {
                    "run_id": self._state.run_id,
                    "status": self._state.status,
                    "dry_run": self._state.dry_run,
                    "target_time": self._state.target_time,
                    "planned_click_time": self._state.planned_click_time,
                    "actual_click_time": self._state.actual_click_time,
                    "click_error_ms": self._state.click_error_ms,
                    "click_call_ms": self._state.click_call_ms,
                    "click_coords": self._state.click_coords,
                    "message": self._state.message,
                    "started_at": self._state.started_at,
                    "finished_at": self._state.finished_at,
                    "logs": list(self._logs),
                    "run_state": state_dict,
                }
            )
            return record

    def snapshot(self, clock: ClockStatus) -> Dict[str, Any]:
        with self._lock:
            state = RunState(**self._state.as_dict())
            state.logs = list(self._logs)
        state.current_adjusted_time = fmt_dt(clock.adjusted_now())
        if state.status == "running" and state.planned_click_time:
            try:
                click_dt = datetime.strptime(state.planned_click_time, "%Y-%m-%d %H:%M:%S.%f")
                click_dt = click_dt.replace(tzinfo=LOCAL_TZ)
                remaining_ms = (click_dt - clock.adjusted_now()).total_seconds() * 1000
                state.remaining_ms = max(remaining_ms, 0.0)
            except Exception:
                pass
        return state.as_dict()

    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def stop(self) -> None:
        if not self.is_running():
            return
        self._cancel_event.set()
        self._log("已请求取消等待中的任务。")

    def start(
        self,
        config: AppConfig,
        clock: ClockStatus,
        run_metadata: Dict[str, Any],
        on_finished,
        printer=print,
    ) -> None:
        if self.is_running():
            raise AppError("已有任务在运行中，请先取消或等待结束")

        target_dt = resolve_target_datetime(clock, config)
        click_dt = target_dt - timedelta(milliseconds=config.send_delay_ms)
        if click_dt <= clock.adjusted_now():
            raise AppError("点击时间已经过去，请调整 target_time 或 send_delay_ms")

        click_x, click_y = config.require_click_coordinates()
        self._cancel_event.clear()
        with self._lock:
            self._logs.clear()
            self._active_record_meta = dict(run_metadata)
            self._on_finished = on_finished
            self._state = RunState(
                run_id=run_metadata.get("run_id"),
                status="running",
                dry_run=config.dry_run,
                target_time=fmt_dt(target_dt),
                planned_click_time=fmt_dt(click_dt),
                current_adjusted_time=fmt_dt(clock.adjusted_now()),
                remaining_ms=(click_dt - clock.adjusted_now()).total_seconds() * 1000,
                click_coords=f"{click_x}, {click_y}",
                started_at=fmt_dt(now_local()),
                message="等待执行中",
                logs=[],
            )
        self._log(
            f"任务开始。target={fmt_dt(target_dt)} | click={fmt_dt(click_dt)} | "
            f"dry_run={config.dry_run} | coords=({click_x}, {click_y}) | "
            f"offset_ms={clock.offset_seconds * 1000:.3f}"
        )

        self._thread = threading.Thread(
            target=self._run_thread,
            args=(config, clock, target_dt, click_dt, click_x, click_y, printer),
            daemon=True,
            name="click-runner",
        )
        self._thread.start()

    def _run_thread(
        self,
        config: AppConfig,
        clock: ClockStatus,
        target_dt: datetime,
        click_dt: datetime,
        click_x: int,
        click_y: int,
        printer,
    ) -> None:
        try:
            warning_sent = False
            click_ts = click_dt.timestamp()
            while True:
                if self._cancel_event.is_set():
                    with self._lock:
                        self._state.status = "cancelled"
                        self._state.message = "用户取消了任务"
                        self._state.finished_at = fmt_dt(now_local())
                    self._log("任务已取消。")
                    self._emit_finished_record(self._build_record())
                    return

                now_adjusted = clock.adjusted_now()
                remaining = click_ts - now_adjusted.timestamp()
                with self._lock:
                    self._state.current_adjusted_time = fmt_dt(now_adjusted)
                    self._state.remaining_ms = max(remaining * 1000, 0.0)

                if not warning_sent and remaining <= 10:
                    warning_sent = True
                    play_warning_sound()
                    self._log("警告：距离点击时间不足 10 秒，请不要移动窗口或鼠标。")
                    printer("警告：距离点击时间不足 10 秒，请不要移动窗口或鼠标。")

                if remaining <= 0:
                    break

                if remaining > 2:
                    time.sleep(min(0.5, remaining - 1.8))
                elif remaining > 0.1:
                    time.sleep(min(0.01, remaining / 2))
                elif remaining > 0.02:
                    time.sleep(0.001)
                else:
                    while clock.adjusted_timestamp() < click_ts:
                        if self._cancel_event.is_set():
                            with self._lock:
                                self._state.status = "cancelled"
                                self._state.message = "用户取消了任务"
                                self._state.finished_at = fmt_dt(now_local())
                            self._log("任务已取消。")
                            self._emit_finished_record(self._build_record())
                            return
                    break

            dispatch_dt = clock.adjusted_now()
            error_ms = (dispatch_dt - click_dt).total_seconds() * 1000
            if config.dry_run:
                message = "DRY RUN: would click now"
                printer(message)
                self._log(message)
            else:
                gui = ensure_pyautogui()
                gui.click(click_x, click_y)
                message = f"已执行一次点击: ({click_x}, {click_y})"
                printer(message)
                self._log(message)
            completed_dt = clock.adjusted_now()
            click_call_ms = (completed_dt - dispatch_dt).total_seconds() * 1000
            with self._lock:
                before_connections = dict(self._active_record_meta.get("wechat_connections_before") or {})
            after_connections = snapshot_wechat_connections()
            wechat_observation = compare_wechat_connections(before_connections, after_connections)
            with self._lock:
                self._active_record_meta["wechat_observation"] = wechat_observation

            with self._lock:
                self._state.status = "finished"
                self._state.actual_click_time = fmt_dt(dispatch_dt)
                self._state.click_error_ms = error_ms
                self._state.click_call_ms = click_call_ms
                self._state.remaining_ms = 0.0
                self._state.message = message
                self._state.finished_at = fmt_dt(now_local())
            self._log(
                f"任务结束。planned_click={fmt_dt(click_dt)} | dispatch={fmt_dt(dispatch_dt)} | "
                f"error_ms={error_ms:.3f} | click_call_ms={click_call_ms:.3f}"
            )
            self._emit_finished_record(self._build_record())
        except Exception as exc:
            traceback_text = traceback.format_exc()
            with self._lock:
                self._state.status = "error"
                self._state.message = str(exc)
                self._state.finished_at = fmt_dt(now_local())
            self._log(f"任务异常: {exc}\n{traceback_text}")
            self._emit_finished_record(self._build_record())


class BotApp:
    def __init__(self, config_path: Path) -> None:
        self.config_store = ConfigStore(config_path)
        self.config = self.config_store.load()
        self.clock = sync_ntp_clock(self.config.ntp_servers)
        self.history_store = RunHistoryStore(config_path.resolve().parent / RUN_HISTORY_FILENAME)
        self.latency_prober = LatencyProber(
            host=self.config.latency_probe_host,
            interval_sec=self.config.latency_probe_interval_sec,
        )
        self.runner = ClickRunner()
        self._lock = threading.Lock()

    def _handle_finished_run(self, record: Dict[str, Any]) -> None:
        self.history_store.append_record(record)

    def network_environment(self) -> Dict[str, Any]:
        return get_network_environment(self.config.latency_probe_host)

    def network_health(self) -> Dict[str, Any]:
        return evaluate_network_health(self.latency_prober.snapshot())

    def save_config(self, config: AppConfig) -> AppConfig:
        with self._lock:
            self.config = config
            self.config_store.save(config)
            self.latency_prober.reconfigure(
                host=config.latency_probe_host,
                interval_sec=config.latency_probe_interval_sec,
            )
        return self.config

    def reload_config(self) -> AppConfig:
        with self._lock:
            self.config = self.config_store.load()
            self.latency_prober.reconfigure(
                host=self.config.latency_probe_host,
                interval_sec=self.config.latency_probe_interval_sec,
            )
        return self.config

    def sync_clock(self) -> ClockStatus:
        with self._lock:
            self.clock = sync_ntp_clock(self.config.ntp_servers)
        return self.clock

    def start_latency_probe(self) -> Dict[str, Any]:
        self.latency_prober.start()
        return self.latency_prober.snapshot()

    def stop_latency_probe(self) -> Dict[str, Any]:
        self.latency_prober.stop()
        return self.latency_prober.snapshot()

    def probe_latency_once(self) -> Dict[str, Any]:
        return self.latency_prober.probe_once()

    def calibrate(self, countdown_sec: Optional[int] = None) -> tuple[int, int]:
        secs = countdown_sec or self.config.click_confirm_countdown_sec
        return calibrate_click_position(secs)

    def save_click_coordinates(self, click_x: int, click_y: int) -> AppConfig:
        updated = self.config.with_overrides(click_x=int(click_x), click_y=int(click_y))
        return self.save_config(updated)

    def record_feedback(
        self,
        *,
        run_id: str,
        observed_delta_ms: float,
        notes: Optional[str],
    ) -> Dict[str, Any]:
        self.history_store.record_feedback(
            run_id=run_id,
            observed_delta_ms=observed_delta_ms,
            notes=notes,
        )
        return self.snapshot()

    def apply_recommended_delay(self) -> Dict[str, Any]:
        environment = self.network_environment()
        recommendation = self.history_store.recommendation(
            self.config.send_delay_ms,
            environment.get("signature"),
        )
        if not recommendation.get("has_recommendation"):
            raise AppError("还没有足够的人工反馈，暂时没有可应用的建议")
        recommended_send_delay_ms = int(recommendation["recommended_send_delay_ms"])
        updated = self.config.with_overrides(send_delay_ms=recommended_send_delay_ms)
        self.save_config(updated)
        return self.snapshot()

    def export_history(self) -> Dict[str, Any]:
        environment = self.network_environment()
        return self.history_store.export_payload(
            self.config.send_delay_ms,
            environment.get("signature"),
        )

    def start_run(
        self,
        dry_run_override: Optional[bool] = None,
        target_time_override: Optional[str] = None,
        target_date_override: Optional[str] = None,
        delay_ms_override: Optional[int] = None,
        confirm_text: Optional[str] = None,
        sync_time_first: bool = True,
    ) -> Dict[str, Any]:
        with self._lock:
            config = self.config
        run_config = config.with_overrides(
            dry_run=dry_run_override if dry_run_override is not None else config.dry_run,
            target_time=target_time_override,
            target_date=target_date_override,
            send_delay_ms=delay_ms_override,
        )
        if not run_config.dry_run and confirm_text != "YES":
            raise AppError("正式运行前必须输入 YES 确认")
        if sync_time_first:
            self.sync_clock()
        self.start_latency_probe()
        network_environment = self.network_environment()
        latency_snapshot = self.latency_prober.snapshot()
        run_metadata = {
            "run_id": make_run_id(),
            "config_snapshot": run_config.to_json_dict(),
            "clock_snapshot_at_start": self.clock.as_dict(),
            "latency_snapshot_at_start": latency_snapshot,
            "network_environment": network_environment,
            "network_health_at_start": evaluate_network_health(latency_snapshot),
            "wechat_connections_before": snapshot_wechat_connections(),
            "recorded_at": fmt_dt(now_local()),
        }
        self.runner.start(
            run_config,
            self.clock,
            run_metadata,
            self._handle_finished_run,
        )
        return self.snapshot()

    def stop_run(self) -> Dict[str, Any]:
        self.runner.stop()
        return self.snapshot()

    def snapshot(self) -> Dict[str, Any]:
        run_snapshot = self.runner.snapshot(self.clock)
        environment = self.network_environment()
        health = self.network_health()
        return {
            "config": self.config.to_json_dict(),
            "clock": self.clock.as_dict(),
            "latency": self.latency_prober.snapshot(),
            "network_environment": environment,
            "network_health": health,
            "run": run_snapshot,
            "logs": run_snapshot.get("logs", []),
            "history": self.history_store.history_snapshot(
                self.config.send_delay_ms,
                environment.get("signature"),
            ),
        }


def print_clock_status(clock: ClockStatus) -> None:
    print(f"system time      : {clock.as_dict()['system_time']}")
    print(f"ntp adjusted time: {clock.as_dict()['adjusted_time']}")
    print(f"offset ms        : {clock.offset_seconds * 1000:.3f}")
    if clock.source == "ntp":
        print(f"ntp source       : {clock.server}")
    else:
        print("ntp source       : system fallback")
    if clock.errors:
        print("ntp notes        :")
        for item in clock.errors:
            print(f"  - {item}")


def print_latency_status(snapshot: Dict[str, Any]) -> None:
    print(
        "latency probe    : host={host} | latest={latest} | avg={avg} | min={minv} | stdev={stdev} | recent_avg={recent}".format(
            host=snapshot["host"],
            latest=f"{snapshot['latest_ms']:.3f} ms" if snapshot["latest_ms"] is not None else "N/A",
            avg=f"{snapshot['avg_ms']:.3f} ms" if snapshot["avg_ms"] is not None else "N/A",
            minv=f"{snapshot['min_ms']:.3f} ms" if snapshot["min_ms"] is not None else "N/A",
            stdev=f"{snapshot['stdev_ms']:.3f} ms" if snapshot["stdev_ms"] is not None else "N/A",
            recent=f"{snapshot['recent_avg_ms']:.3f} ms" if snapshot["recent_avg_ms"] is not None else "N/A",
        )
    )
    print("note             : RTT is only a general TCP probe, not WeChat Moments server RTT.")


def cli_calibrate(app: BotApp) -> None:
    config = app.config
    x, y = app.calibrate(config.click_confirm_countdown_sec)
    should_save = input("是否保存到 config.json？输入 y 保存，其它键取消: ").strip().lower()
    if should_save == "y":
        updated = config.with_overrides(click_x=x, click_y=y)
        app.save_config(updated)
        print("已保存坐标到 config.json")
    else:
        print("未保存，config.json 保持不变")


def cli_monitor_run(app: BotApp) -> None:
    last_line = ""
    while app.runner.is_running():
        snap = app.snapshot()
        run = snap["run"]
        clock = snap["clock"]
        latency = snap["latency"]
        latest = f"{latency['latest_ms']}ms" if latency["latest_ms"] is not None else "N/A"
        avg = f"{latency['avg_ms']}ms" if latency["avg_ms"] is not None else "N/A"
        minv = f"{latency['min_ms']}ms" if latency["min_ms"] is not None else "N/A"
        stdev = f"{latency['stdev_ms']}ms" if latency["stdev_ms"] is not None else "N/A"
        line = (
            f"\rcurrent={clock['adjusted_time']} | target={run['target_time']} | "
            f"click={run['planned_click_time']} | remaining="
            f"{(run['remaining_ms'] or 0) / 1000:.3f}s | offset={clock['offset_ms']}ms | "
            f"latency latest/avg/min/stdev={latest}/{avg}/{minv}/{stdev} | "
            f"dry_run={run['dry_run']} | coords={run['click_coords']}"
        )
        if line != last_line:
            print(line, end="", flush=True)
            last_line = line
        time.sleep(0.2 if (run["remaining_ms"] or 0) < 2500 else 1.0)
    print()
    final_snapshot = app.snapshot()
    run = final_snapshot["run"]
    print(f"run status       : {run['status']}")
    print(f"actual click time: {run['actual_click_time']}")
    print(f"click error ms   : {run['click_error_ms']}")
    print(f"click call ms    : {run['click_call_ms']}")
    if run["message"]:
        print(f"message          : {run['message']}")


def cli_run(app: BotApp, args: argparse.Namespace, force_dry_run: Optional[bool]) -> None:
    dry_run_value = force_dry_run if force_dry_run is not None else None
    target_override = args.target
    delay_override = args.delay_ms
    date_override = args.target_date

    app.reload_config()
    app.sync_clock()
    print("提示：请确认当前终端/Python 已在 macOS“辅助功能”中获得权限。")
    print_clock_status(app.clock)
    latency_snapshot = app.probe_latency_once()
    print_latency_status(latency_snapshot)

    config_preview = app.config.with_overrides(
        dry_run=dry_run_value if dry_run_value is not None else app.config.dry_run,
        target_time=target_override,
        target_date=date_override,
        send_delay_ms=delay_override,
    )
    click_x, click_y = config_preview.require_click_coordinates()
    target_dt = resolve_target_datetime(app.clock, config_preview)
    click_dt = target_dt - timedelta(milliseconds=config_preview.send_delay_ms)
    print(f"target time      : {fmt_dt(target_dt)}")
    print(f"planned click    : {fmt_dt(click_dt)}")
    print(f"current adjusted : {fmt_dt(app.clock.adjusted_now())}")
    print(f"remaining        : {(click_dt - app.clock.adjusted_now()).total_seconds():.3f} s")
    print(f"dry_run          : {config_preview.dry_run}")
    print(f"click coords     : ({click_x}, {click_y})")

    if not config_preview.dry_run:
        confirm = input("正式运行将真的点击一次固定坐标。请输入 YES 确认: ").strip()
    else:
        confirm = None

    app.start_run(
        dry_run_override=dry_run_value,
        target_time_override=target_override,
        target_date_override=date_override,
        delay_ms_override=delay_override,
        confirm_text=confirm,
        sync_time_first=False,
    )
    cli_monitor_run(app)


def make_test_target(reference_dt: datetime, seconds_from_now: int = 5) -> tuple[str, str]:
    future = reference_dt + timedelta(seconds=seconds_from_now)
    return future.strftime("%H:%M:%S"), future.date().isoformat()


class AppRequestHandler(BaseHTTPRequestHandler):
    app_instance: BotApp

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _read_json(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length).decode("utf-8")
        if not raw.strip():
            return {}
        return json.loads(raw)

    def _send_json(self, payload: Dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, html: str) -> None:
        body = html.encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_html_file(self, path: Path) -> None:
        body = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle_error(self, exc: Exception) -> None:
        status = HTTPStatus.BAD_REQUEST if isinstance(exc, AppError) else HTTPStatus.INTERNAL_SERVER_ERROR
        payload = {
            "error": str(exc),
        }
        if not isinstance(exc, AppError):
            payload["traceback"] = traceback.format_exc()
        self._send_json(payload, status=int(status))

    def do_GET(self) -> None:
        try:
            if self.path == "/":
                if LOCAL_WEB_PATH.exists():
                    self._send_html_file(LOCAL_WEB_PATH)
                else:
                    self._send_html(WEB_HTML)
                return
            if self.path == "/api/status":
                self._send_json(self.app_instance.snapshot())
                return
            if self.path == "/api/config":
                self._send_json({"config": self.app_instance.config.to_json_dict()})
                return
            if self.path == "/api/history":
                self._send_json(self.app_instance.snapshot().get("history", {}))
                return
            if self.path == "/api/history/export":
                self._send_json(self.app_instance.export_history())
                return
            self._send_json({"error": "Not found"}, status=404)
        except Exception as exc:
            self._handle_error(exc)

    def do_POST(self) -> None:
        try:
            body = self._read_json()
            if self.path == "/api/config":
                config_data = body.get("config", {})
                config = AppConfig.from_mapping(config_data)
                saved = self.app_instance.save_config(config)
                self._send_json({"config": saved.to_json_dict()})
                return
            if self.path == "/api/time-sync":
                clock = self.app_instance.sync_clock()
                self._send_json({"clock": clock.as_dict(), "snapshot": self.app_instance.snapshot()})
                return
            if self.path == "/api/latency/probe":
                snapshot = self.app_instance.probe_latency_once()
                self._send_json({"latency": snapshot, "snapshot": self.app_instance.snapshot()})
                return
            if self.path == "/api/latency/start":
                snapshot = self.app_instance.start_latency_probe()
                self._send_json({"latency": snapshot, "snapshot": self.app_instance.snapshot()})
                return
            if self.path == "/api/latency/stop":
                snapshot = self.app_instance.stop_latency_probe()
                self._send_json({"latency": snapshot, "snapshot": self.app_instance.snapshot()})
                return
            if self.path == "/api/calibrate":
                countdown_sec = int(body.get("countdown_sec", self.app_instance.config.click_confirm_countdown_sec))
                click_x, click_y = self.app_instance.calibrate(countdown_sec)
                saved = self.app_instance.save_click_coordinates(click_x, click_y)
                self._send_json({
                    "click_x": click_x,
                    "click_y": click_y,
                    "config": saved.to_json_dict(),
                })
                return
            if self.path == "/api/run":
                snapshot = self.app_instance.start_run(
                    dry_run_override=body.get("dry_run"),
                    target_time_override=body.get("target_time"),
                    target_date_override=body.get("target_date"),
                    delay_ms_override=body.get("send_delay_ms"),
                    confirm_text=body.get("confirm_text"),
                    sync_time_first=True,
                )
                self._send_json(snapshot)
                return
            if self.path == "/api/test-dry-run":
                target_time, target_date = make_test_target(
                    self.app_instance.clock.adjusted_now(),
                    5,
                )
                snapshot = self.app_instance.start_run(
                    dry_run_override=True,
                    target_time_override=target_time,
                    target_date_override=target_date,
                    delay_ms_override=0,
                    confirm_text=None,
                    sync_time_first=True,
                )
                self._send_json(snapshot)
                return
            if self.path == "/api/run/stop":
                snapshot = self.app_instance.stop_run()
                self._send_json(snapshot)
                return
            if self.path == "/api/feedback":
                snapshot = self.app_instance.record_feedback(
                    run_id=str(body.get("run_id", "")).strip(),
                    observed_delta_ms=float(body.get("observed_delta_ms")),
                    notes=body.get("notes"),
                )
                self._send_json(snapshot)
                return
            if self.path == "/api/recommendation/apply":
                snapshot = self.app_instance.apply_recommended_delay()
                self._send_json(snapshot)
                return
            self._send_json({"error": "Not found"}, status=404)
        except Exception as exc:
            self._handle_error(exc)


def serve_web(app: BotApp, host: str, port: int) -> None:
    handler_cls = type("LocalHandler", (AppRequestHandler,), {})
    handler_cls.app_instance = app
    server = ThreadingHTTPServer((host, port), handler_cls)
    print(f"网页前端已启动: http://{host}:{port}")
    print("请在浏览器打开上面的地址。")
    print("提示：正式点击前，请先确保终端/Python 已授予 macOS Accessibility 权限。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n收到中断，正在关闭服务...")
    finally:
        server.server_close()
        app.stop_latency_probe()


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="macOS local one-time timed click helper for WeChat Moments send button."
    )
    mode = parser.add_mutually_exclusive_group(required=False)
    mode.add_argument("--calibrate", action="store_true", help="进入安全坐标校准流程")
    mode.add_argument("--run", action="store_true", help="按配置执行一次任务")
    mode.add_argument("--dry-run", action="store_true", help="按配置执行一次 dry-run 任务")
    mode.add_argument("--web", action="store_true", help="启动本地网页前端")
    parser.add_argument("--target", help="覆盖 target_time，例如 18:00:05")
    parser.add_argument("--target-date", help="覆盖 target_date，例如 2026-05-20")
    parser.add_argument("--delay-ms", type=int, help="覆盖 send_delay_ms，例如 120")
    parser.add_argument("--host", default="127.0.0.1", help="网页前端绑定地址，默认 127.0.0.1")
    parser.add_argument("--port", type=int, default=8765, help="网页前端端口，默认 8765")
    return parser


def main() -> int:
    parser = build_arg_parser()
    args = parser.parse_args()
    config_path = Path(__file__).resolve().parent / CONFIG_FILENAME
    app = BotApp(config_path)

    if args.calibrate:
        cli_calibrate(app)
        return 0

    if args.run:
        cli_run(app, args, force_dry_run=None)
        return 0

    if args.dry_run:
        cli_run(app, args, force_dry_run=True)
        return 0

    if args.web:
        serve_web(app, args.host, args.port)
        return 0

    if args.target or args.target_date or args.delay_ms is not None:
        updated = app.config.with_overrides(
            target_time=args.target,
            target_date=args.target_date,
            send_delay_ms=args.delay_ms,
        )
        app.save_config(updated)
        print("已更新 config.json:")
        print(f"  target_time : {updated.target_time}")
        print(f"  target_date : {updated.target_date}")
        print(f"  send_delay_ms: {updated.send_delay_ms}")
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AppError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        raise SystemExit(2)
