#!/usr/bin/env python3
"""
ARIA 2.0.1 — Android Reasoning & Intelligence Agent (bug-fix release)
=====================================================================
With AI BRAIN IMPROVEMENTS · file attachments · plugins/MCP mgmt
· subagents · adaptive thinking · visualizations · Continue button.

Usage:
    python3 aria.py                          # web UI
    python3 aria.py --headless --input "..."
    python3 aria.py --selftest
    python3 aria.py --port 8790
    python3 aria.py --pair <port> <code>
"""
from __future__ import annotations

import os, sys, re, json, time, uuid, queue, shlex, shutil, signal, socket
import base64, hashlib, threading, subprocess, tempfile, argparse, platform
import logging, webbrowser, textwrap
from datetime import datetime, timedelta
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
from typing import Optional, Any

# ============================================================================
# BOOTSTRAP
# ============================================================================
VERSION = "ARIA 2.0.1"
BRAND = "ARIA"
TAGLINE = "Android Reasoning & Intelligence Agent"

def _which(cmd): return shutil.which(cmd) is not None
def _is_termux(): return "com.termux" in os.environ.get("PREFIX", "") or os.path.exists("/data/data/com.termux")
def _has_pkg_mgr(): return _which("pkg")

def _pip_install(pkg):
    try:
        r = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", pkg],
                            capture_output=True, timeout=120)
        return r.returncode == 0
    except Exception: return False

def _pkg_install(pkg):
    if not _has_pkg_mgr(): return False
    try:
        print(f"  installing {pkg}...", file=sys.stderr, flush=True)
        r = subprocess.run(["pkg", "install", "-y", pkg], capture_output=True, timeout=300)
        return r.returncode == 0
    except Exception: return False

def bootstrap_dependencies():
    print(f"[{BRAND}] checking dependencies...", file=sys.stderr)
    for module, pip_name in {"requests": "requests", "PIL": "Pillow"}.items():
        try: __import__(module)
        except ImportError:
            print(f"  missing: {module} — installing", file=sys.stderr, flush=True)
            if not _pip_install(pip_name):
                print(f"  ⚠ could not install {pip_name}", file=sys.stderr)
    if _is_termux() and _has_pkg_mgr():
        for pkg, binary in [("android-tools", "adb"), ("termux-api", "termux-open-url")]:
            if not _which(binary):
                print(f"  installing termux pkg: {pkg}", file=sys.stderr, flush=True)
                _pkg_install(pkg)

bootstrap_dependencies()

try:
    import requests
    REQUESTS_OK = True
except ImportError: REQUESTS_OK = False

try:
    from PIL import Image as _PILImage
    PIL_OK = True
except ImportError: PIL_OK = False

try:
    import xml.etree.ElementTree as ET
    ET_OK = True
except ImportError: ET_OK = False

# ============================================================================
# CONSTANTS
# ============================================================================
ARIA_HOME = os.path.expanduser("~/.aria")
SETTINGS_FILE = os.path.join(ARIA_HOME, "settings.json")
SESSIONS_FILE = os.path.join(ARIA_HOME, "sessions.json")
HISTORY_FILE = os.path.join(ARIA_HOME, "history.json")
SCHEDULES_FILE = os.path.join(ARIA_HOME, "schedules.json")
LEARNINGS_FILE = os.path.join(ARIA_HOME, "learnings.json")
MCP_FILE = os.path.join(ARIA_HOME, "mcp_servers.json")
AUDIT_FILE = os.path.join(ARIA_HOME, "audit.log")
PLUGINS_DIR = os.path.join(ARIA_HOME, "plugins")
ATTACHMENTS_DIR = os.path.join(ARIA_HOME, "attachments")
LOG_FILE = os.path.join(ARIA_HOME, "aria.log")
SHORTCUTS_DIR = os.path.expanduser("~/.shortcuts")
DEFAULT_PORT = 8790

for _d in (ARIA_HOME, PLUGINS_DIR, ATTACHMENTS_DIR):
    os.makedirs(_d, exist_ok=True)

logging.basicConfig(filename=LOG_FILE, level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s")

COLORS = {
    "bg": "#0f172a", "panel": "#1e293b", "panel2": "#334155", "border": "#475569",
    "text": "#e2e8f0", "dim": "#94a3b8", "primary": "#6366f1", "accent": "#8b5cf6",
    "success": "#10b981", "warning": "#f59e0b", "danger": "#ef4444", "info": "#06b6d4",
}

PROVIDERS = {
    "openai": {"label": "OpenAI", "default_model": "gpt-4o-mini",
               "models": ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "gpt-4.1",
                          "o4-mini", "o3-mini", "o1", "o3"],
               "vision_models": ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "gpt-4.1",
                                 "gpt-4-turbo", "o1", "o3"],
               "key_env": "OPENAI_API_KEY",
               "key_url": "https://platform.openai.com/api-keys", "adapter": "openai"},
    "anthropic": {"label": "Anthropic", "default_model": "claude-sonnet-4-5",
                  "models": ["claude-sonnet-4-5", "claude-opus-4-1",
                             "claude-haiku-4-5", "claude-3-5-sonnet-latest"],
                  "vision_models": ["claude-sonnet-4-5", "claude-opus-4-1",
                                    "claude-haiku-4-5", "claude-3-5-sonnet-latest"],
                  "key_env": "ANTHROPIC_API_KEY",
                  "key_url": "https://console.anthropic.com/settings/keys", "adapter": "anthropic"},
    "gemini": {"label": "Google Gemini", "default_model": "gemini-2.0-flash",
               "models": ["gemini-2.0-flash", "gemini-1.5-flash-latest",
                          "gemini-1.5-pro-latest"],
               "vision_models": ["gemini-2.0-flash", "gemini-1.5-flash-latest",
                                 "gemini-1.5-pro-latest"],
               "key_env": "GEMINI_API_KEY",
               "key_url": "https://aistudio.google.com/app/apikey", "adapter": "gemini"},
    "deepseek": {"label": "DeepSeek", "default_model": "deepseek-chat",
                 "models": ["deepseek-chat", "deepseek-reasoner"], "vision_models": [],
                 "key_env": "DEEPSEEK_API_KEY",
                 "key_url": "https://platform.deepseek.com/api_keys",
                 "adapter": "openai", "base_url": "https://api.deepseek.com/chat/completions"},
    "groq": {"label": "Groq", "default_model": "llama-3.3-70b-versatile",
             "models": ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"],
             "vision_models": [], "key_env": "GROQ_API_KEY",
             "key_url": "https://console.groq.com/keys", "adapter": "openai",
             "base_url": "https://api.groq.com/openai/v1/chat/completions"},
    "openrouter": {"label": "OpenRouter", "default_model": "openai/gpt-4o-mini",
                   "models": ["openai/gpt-4o-mini", "anthropic/claude-3.5-sonnet",
                              "google/gemini-flash-1.5", "deepseek/deepseek-chat"],
                   "vision_models": ["openai/gpt-4o-mini", "openai/gpt-4o",
                                     "anthropic/claude-3.5-sonnet"],
                   "key_env": "OPENROUTER_API_KEY",
                   "key_url": "https://openrouter.ai/keys", "adapter": "openai",
                   "base_url": "https://openrouter.ai/api/v1/chat/completions"},
    "mistral": {"label": "Mistral", "default_model": "mistral-small-latest",
                "models": ["mistral-small-latest", "mistral-large-latest"],
                "vision_models": ["pixtral-12b-2409"],
                "key_env": "MISTRAL_API_KEY",
                "key_url": "https://console.mistral.ai/api-keys/",
                "adapter": "openai",
                "base_url": "https://api.mistral.ai/v1/chat/completions"},
}

# ============================================================================
# FILE UTILITIES
# ============================================================================
def atomic_write(path, text, mode=None):
    d = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".aria_", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text or ""); f.flush()
            try: os.fsync(f.fileno())
            except Exception: pass
        if mode is not None:
            try: os.chmod(tmp, mode)
            except Exception: pass
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try: os.remove(tmp)
            except Exception: pass

def atomic_write_json(path, data, mode=None):
    atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False), mode)

def redact(s):
    if not s: return s
    return re.sub(r"(sk-[A-Za-z0-9_\-]{8,}|ghp_\w{20,}|xoxb-\w{10,}|AKIA[0-9A-Z]{16})",
                  "[REDACTED]", str(s))

def safe_filename(s): return re.sub(r"[^\w\-.]", "_", str(s)) or "x"
def shq(s): return shlex.quote(str(s))

# ============================================================================
# ANDROID DEVICE
# ============================================================================
class AndroidDevice:
    def __init__(self):
        self.mode = "none"; self.serial = None; self.info = {}
        self._detect()

    def _detect(self):
        if self._try_root(): self.mode = "root"
        elif self._try_adb(): self.mode = "adb"
        if self.mode != "none": self._load_info()

    def _try_root(self):
        if not _which("su"): return False
        try:
            r = subprocess.run(["su", "-c", "id"], capture_output=True, text=True, timeout=4)
            return "uid=0" in (r.stdout or "")
        except Exception: return False

    def _try_adb(self):
        if not _which("adb"): return False
        try:
            r = subprocess.run(["adb", "devices"], capture_output=True, text=True, timeout=6)
            for line in (r.stdout or "").splitlines():
                if "\tdevice" in line and not line.startswith("List"):
                    self.serial = line.split("\t")[0].strip(); return True
        except Exception: pass
        return False

    def _load_info(self):
        for k, prop in [("model", "ro.product.model"), ("manufacturer", "ro.product.manufacturer"),
                        ("android", "ro.build.version.release"), ("sdk", "ro.build.version.sdk"),
                        ("brand", "ro.product.brand")]:
            ok, out = self.shell(f"getprop {prop}")
            if ok and out.strip(): self.info[k] = out.strip()

    def shell(self, cmd, timeout=30):
        if self.mode == "root": return self._su(cmd, timeout)
        if self.mode == "adb": return self._adb_shell(cmd, timeout)
        return False, "no device access"

    def _su(self, cmd, timeout):
        try:
            r = subprocess.run(["su", "-c", cmd], capture_output=True, text=True, timeout=timeout)
            out = (r.stdout or "")
            if r.returncode != 0 and r.stderr: out += r.stderr
            return r.returncode == 0, out
        except subprocess.TimeoutExpired: return False, f"timeout ({timeout}s)"
        except Exception as e: return False, f"{type(e).__name__}: {e}"

    def _adb_shell(self, cmd, timeout):
        try:
            r = subprocess.run(["adb", "-s", self.serial, "shell", cmd],
                                capture_output=True, text=True, timeout=timeout)
            out = (r.stdout or "")
            if r.returncode != 0 and r.stderr: out += r.stderr
            return r.returncode == 0, out
        except subprocess.TimeoutExpired: return False, f"timeout ({timeout}s)"
        except Exception as e: return False, f"{type(e).__name__}: {e}"

    def screenshot_bytes(self):
        if self.mode == "root":
            try:
                r = subprocess.run(["su", "-c", "screencap -p"], capture_output=True, timeout=15)
                if r.returncode == 0 and r.stdout[:8] == b'\x89PNG\r\n\x1a\n': return r.stdout
            except Exception: pass
        elif self.mode == "adb":
            try:
                r = subprocess.run(["adb", "-s", self.serial, "exec-out", "screencap", "-p"],
                                    capture_output=True, timeout=15)
                if r.returncode == 0 and r.stdout[:8] == b'\x89PNG\r\n\x1a\n': return r.stdout
            except Exception: pass
            try:
                self.shell("screencap -p /sdcard/_aria_shot.png")
                tmp = tempfile.mktemp(suffix=".png")
                subprocess.run(["adb", "-s", self.serial, "pull", "/sdcard/_aria_shot.png", tmp],
                                capture_output=True, timeout=15)
                if os.path.exists(tmp):
                    data = open(tmp, "rb").read()
                    try: os.remove(tmp)
                    except Exception: pass
                    if data[:8] == b'\x89PNG\r\n\x1a\n': return data
            except Exception: pass
        return None

    def ui_dump(self):
        ok, out = self.shell("uiautomator dump /sdcard/_aria_ui.xml >/dev/null 2>&1 && cat /sdcard/_aria_ui.xml")
        if ok and out.strip().startswith("<?xml"): return out
        if self.mode == "adb":
            self.shell("uiautomator dump /sdcard/window_dump.xml")
            tmp = tempfile.mktemp(suffix=".xml")
            subprocess.run(["adb", "-s", self.serial, "pull", "/sdcard/window_dump.xml", tmp],
                            capture_output=True, timeout=10)
            if os.path.exists(tmp):
                try: data = open(tmp, encoding="utf-8", errors="replace").read()
                finally:
                    try: os.remove(tmp)
                    except Exception: pass
                if data.strip().startswith("<?xml"): return data
        return ""

    def find_elements(self, text=None, resource_id=None, class_name=None, package=None):
        xml = self.ui_dump()
        if not xml or not ET_OK: return []
        try: root = ET.fromstring(xml)
        except Exception: return []
        results = []
        for node in root.iter("node"):
            a = node.attrib
            if text is not None and text not in (a.get("text", "") or ""): continue
            if resource_id and a.get("resource-id", "") != resource_id: continue
            if class_name and a.get("class", "") != class_name: continue
            if package and a.get("package", "") != package: continue
            bounds = a.get("bounds", "")
            m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds)
            if not m: continue
            x1, y1, x2, y2 = map(int, m.groups())
            results.append({"text": a.get("text", ""), "resource_id": a.get("resource-id", ""),
                            "class": a.get("class", ""), "package": a.get("package", ""),
                            "content_desc": a.get("content-desc", ""),
                            "bounds": (x1, y1, x2, y2), "center": ((x1 + x2) // 2, (y1 + y2) // 2),
                            "clickable": a.get("clickable", "false") == "true",
                            "enabled": a.get("enabled", "true") == "true"})
        return results

    def click_element(self, text=None, resource_id=None, class_name=None, index=0):
        matches = self.find_elements(text=text, resource_id=resource_id, class_name=class_name)
        if not matches: return False, f"no element matching text={text!r} id={resource_id!r}"
        if index >= len(matches): return False, f"only {len(matches)} matches, wanted index {index}"
        el = matches[index]; cx, cy = el["center"]
        self.tap(cx, cy)
        label = el["text"] or el["content_desc"] or el["resource_id"] or "element"
        return True, f"tapped {label[:40]!r} at ({cx},{cy})"

    def tap(self, x, y): return self.shell(f"input tap {int(x)} {int(y)}")
    def swipe(self, x1, y1, x2, y2, duration=300):
        return self.shell(f"input swipe {int(x1)} {int(y1)} {int(x2)} {int(y2)} {int(duration)}")
    def type_text(self, text):
        s = str(text).replace(" ", "%s")
        s = "'" + s.replace("'", "'\\''") + "'"
        return self.shell(f"input text {s}")
    def press_key(self, keycode): return self.shell(f"input keyevent {int(keycode)}")

    def launch_app(self, package, activity=None):
        if activity: return self.shell(f"am start -n {package}/{activity}")
        return self.shell(f"monkey -p {package} -c android.intent.category.LAUNCHER 1")

    def force_stop(self, package): return self.shell(f"am force-stop {package}")

    def open_url(self, url):
        q = "'" + url.replace("'", "'\\''") + "'"
        return self.shell(f"am start -a android.intent.action.VIEW -d {q}")

    def screen_size(self):
        ok, out = self.shell("wm size")
        m = re.search(r"(\d+)x(\d+)", out or "")
        return (int(m.group(1)), int(m.group(2))) if m else (1080, 2400)

    def list_packages(self):
        ok, out = self.shell("pm list packages")
        if not ok: return []
        return [l.replace("package:", "").strip() for l in (out or "").splitlines()
                if l.startswith("package:")]

    def pair_wireless(self, pair_port, code):
        try:
            r = subprocess.run(["adb", "pair", f"localhost:{int(pair_port)}"],
                                input=f"{code}\n", capture_output=True, text=True, timeout=30)
            return r.returncode == 0, (r.stdout + r.stderr).strip()
        except Exception as e: return False, str(e)

    def connect_wireless(self, connect_port=5555):
        try:
            r = subprocess.run(["adb", "connect", f"localhost:{int(connect_port)}"],
                                capture_output=True, text=True, timeout=15)
            self._has_adb = self._try_adb()
            if self._has_adb: self.mode = "adb"; self._load_info()
            return r.returncode == 0, (r.stdout + r.stderr).strip()
        except Exception as e: return False, str(e)

    def __repr__(self):
        return (f"<AndroidDevice mode={self.mode} serial={self.serial!r} "
                f"model={self.info.get('model', '?')!r} android={self.info.get('android', '?')!r}>")

# ============================================================================
# SESSIONS + HISTORY
# ============================================================================
class Session:
    def __init__(self, sid, title="", agent="", messages=None):
        self.id = sid; self.title = title or "New chat"; self.agent = agent
        self.messages = list(messages or [])
        self.created = datetime.now().isoformat(timespec="seconds")
        self.updated = self.created
        self.last_run_incomplete = False
        self.attachments = []

    def to_dict(self):
        return {"id": self.id, "title": self.title, "agent": self.agent,
                "messages": self.messages[-80:], "created": self.created,
                "updated": self.updated, "last_run_incomplete": self.last_run_incomplete,
                "attachments": self.attachments[-30:]}

    @classmethod
    def from_dict(cls, d):
        s = cls(d.get("id", ""), d.get("title", ""), d.get("agent", ""), d.get("messages") or [])
        s.created = d.get("created", s.created); s.updated = d.get("updated", s.updated)
        s.last_run_incomplete = bool(d.get("last_run_incomplete", False))
        s.attachments = list(d.get("attachments") or [])
        return s

    def add(self, role, content):
        self.messages.append({"role": role, "content": content or "",
                              "ts": datetime.now().isoformat(timespec="seconds")})
        if len(self.messages) > 80: self.messages = self.messages[-80:]
        self.updated = datetime.now().isoformat(timespec="seconds")

    def preview(self):
        for m in reversed(self.messages):
            if m.get("role") == "user" and (m.get("content") or "").strip():
                return " ".join(str(m["content"]).split())[:60]
        return ""

class SessionStore:
    def __init__(self):
        self.sessions = {}; self.order = []; self.current_id = ""
        self.lock = threading.RLock(); self._load()
        if not self.order: self.create("Main")

    def _load(self):
        if not os.path.exists(SESSIONS_FILE): return
        try: data = json.load(open(SESSIONS_FILE, encoding="utf-8"))
        except Exception: return
        if not isinstance(data, dict): return
        self.current_id = data.get("current") or ""
        for d in (data.get("sessions") or []):
            try:
                s = Session.from_dict(d)
                if s.id: self.sessions[s.id] = s; self.order.append(s.id)
            except Exception: pass
        if self.current_id not in self.sessions:
            self.current_id = self.order[0] if self.order else ""

    def save(self):
        with self.lock:
            payload = {"current": self.current_id,
                        "sessions": [self.sessions[i].to_dict() for i in self.order if i in self.sessions]}
            try: atomic_write_json(SESSIONS_FILE, payload)
            except Exception as e: logging.warning(f"session save: {e}")

    def create(self, title="", agent=""):
        sid = safe_filename(datetime.now().strftime("s%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6])
        s = Session(sid, title or "New chat", agent)
        with self.lock: self.sessions[sid] = s; self.order.append(sid); self.current_id = sid
        self.save(); return s

    def current(self): return self.sessions.get(self.current_id)
    def switch(self, sid):
        if sid in self.sessions: self.current_id = sid; self.save(); return True
        return False
    def rename(self, sid, title):
        s = self.sessions.get(sid)
        if not s: return False
        s.title = (title or "").strip() or "Untitled"; self.save(); return True
    def delete(self, sid):
        with self.lock:
            if sid not in self.sessions: return False
            self.sessions.pop(sid, None)
            if sid in self.order: self.order.remove(sid)
            if self.current_id == sid: self.current_id = self.order[0] if self.order else ""
        if not self.order: self.create("Main")
        self.save(); return True
    def list_all(self): return [self.sessions[i] for i in self.order if i in self.sessions]

class HistoryStore:
    MAX = 300
    def __init__(self):
        self.entries = []; self._load()
    def _load(self):
        if os.path.exists(HISTORY_FILE):
            try: self.entries = json.load(open(HISTORY_FILE, encoding="utf-8"))[-self.MAX:]
            except Exception: pass
    def add(self, agent, command, success):
        self.entries.append({"agent": agent, "command": command, "success": success,
                             "ts": datetime.now().isoformat(timespec="seconds")})
        if len(self.entries) > self.MAX: self.entries = self.entries[-self.MAX:]
        try: atomic_write_json(HISTORY_FILE, self.entries)
        except Exception: pass
    def recent(self, limit=20): return list(reversed(self.entries[-limit:]))

# ============================================================================
# LEARNING STORE (AI BRAIN IMPROVEMENTS)
# ============================================================================
class LearningStore:
    def __init__(self):
        self.learnings = {}; self.lock = threading.Lock(); self._load()
    def _load(self):
        if os.path.exists(LEARNINGS_FILE):
            try: self.learnings = json.load(open(LEARNINGS_FILE, encoding="utf-8"))
            except Exception: self.learnings = {}
    def save(self):
        try: atomic_write_json(LEARNINGS_FILE, self.learnings)
        except Exception as e: logging.warning(f"learnings save: {e}")
    @staticmethod
    def _signature(agent, inp):
        return hashlib.sha256(f"{agent}::{inp.lower().strip()}".encode()).hexdigest()[:16]
    @staticmethod
    def _words(s): return set(re.findall(r"[a-z0-9]{3,}", s.lower()))

    def record_success(self, agent, user_input, tool_sequence, summary):
        if not tool_sequence or not summary: return
        key = self._signature(agent, user_input)
        entry = {"agent": agent, "input": user_input[:200],
                 "tools": [{"name": t.get("name"), "args": t.get("args") or {}, "ok": t.get("ok")}
                           for t in tool_sequence[:25]],
                 "summary": summary[:600],
                 "ts": datetime.now().isoformat(timespec="seconds"), "use_count": 1}
        with self.lock:
            if key in self.learnings:
                old = self.learnings[key]
                old["tools"] = entry["tools"]; old["summary"] = entry["summary"]
                old["ts"] = entry["ts"]; old["use_count"] = old.get("use_count", 1) + 1
            else:
                self.learnings[key] = entry
            if len(self.learnings) > 200:
                items = sorted(self.learnings.items(), key=lambda kv: kv[1].get("ts", ""))
                for k, _ in items[:len(self.learnings) - 200]:
                    self.learnings.pop(k, None)
            self.save()

    def find_similar(self, agent, user_input, max_results=3):
        words = self._words(user_input)
        if not words: return []
        scored = []
        with self.lock:
            for entry in self.learnings.values():
                if entry.get("agent") != agent: continue
                ew = self._words(entry.get("input", ""))
                if not ew: continue
                overlap = len(words & ew) / max(len(words), 1)
                if overlap >= 0.35:
                    scored.append((overlap + entry.get("use_count", 1) * 0.02, entry))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [dict(e) for _, e in scored[:max_results]]

    def all(self):
        with self.lock:
            return sorted(self.learnings.values(), key=lambda e: e.get("ts", ""), reverse=True)

    def remove(self, key):
        with self.lock:
            if key in self.learnings:
                self.learnings.pop(key, None); self.save(); return True
        return False

# ============================================================================
# ATTACHMENT STORE
# ============================================================================
class AttachmentStore:
    def __init__(self):
        self.dir = ATTACHMENTS_DIR
        os.makedirs(self.dir, exist_ok=True)
        self.index = {}; self._load_index()
    def _index_path(self): return os.path.join(self.dir, "index.json")
    def _load_index(self):
        if os.path.exists(self._index_path()):
            try: self.index = json.load(open(self._index_path(), encoding="utf-8"))
            except Exception: self.index = {}
    def _save_index(self):
        try: atomic_write_json(self._index_path(), self.index)
        except Exception as e: logging.warning(f"attachment index: {e}")
    def add(self, name, mime, data):
        att_id = uuid.uuid4().hex[:12]
        safe = safe_filename(name)
        path = os.path.join(self.dir, f"{att_id}__{safe}")
        with open(path, "wb") as f: f.write(data)
        meta = {"id": att_id, "name": name, "path": path,
                "mime": mime or "application/octet-stream", "size": len(data),
                "ts": datetime.now().isoformat(timespec="seconds")}
        self.index[att_id] = meta; self._save_index(); return meta
    def get(self, att_id): return self.index.get(att_id)
    def list(self): return sorted(self.index.values(), key=lambda m: m.get("ts", ""), reverse=True)
    def delete(self, att_id):
        meta = self.index.pop(att_id, None)
        if not meta: return False
        try: os.remove(meta["path"])
        except Exception: pass
        self._save_index(); return True
    def read_text(self, att_id, max_chars=8000):
        meta = self.get(att_id)
        if not meta: return False, f"attachment '{att_id}' not found"
        try:
            data = open(meta["path"], encoding="utf-8", errors="replace").read()
            return True, data[:max_chars] + ("…" if len(data) > max_chars else "")
        except Exception as e: return False, str(e)
    def read_bytes(self, att_id):
        meta = self.get(att_id)
        if not meta: return False, b"", ""
        try: return True, open(meta["path"], "rb").read(), meta.get("mime", "")
        except Exception: return False, b"", ""

# ============================================================================
# MCP CONFIG MANAGER
# ============================================================================
class MCPManager:
    def __init__(self):
        self.servers = []; self._load()
    def _load(self):
        if os.path.exists(MCP_FILE):
            try:
                data = json.load(open(MCP_FILE, encoding="utf-8"))
                if isinstance(data, dict) and "servers" in data: self.servers = data["servers"]
                elif isinstance(data, list): self.servers = data
            except Exception: self.servers = []
    def save(self):
        try: atomic_write_json(MCP_FILE, {"servers": self.servers})
        except Exception as e: logging.warning(f"mcp save: {e}")
    def add(self, name, command, args=None, env=None):
        entry = {"name": name, "command": command, "args": args or [],
                 "env": env or {}, "enabled": True}
        self.servers.append(entry); self.save(); return entry
    def remove(self, name):
        before = len(self.servers)
        self.servers = [s for s in self.servers if s.get("name") != name]
        if len(self.servers) < before: self.save(); return True
        return False
    def update(self, name, **kw):
        for s in self.servers:
            if s.get("name") == name: s.update(kw); self.save(); return True
        return False
    def list(self): return list(self.servers)

# ============================================================================
# PLUGINS
# ============================================================================
class Plugin:
    name = ""; description = ""
    schema = {"type": "object", "properties": {}, "required": []}
    def run(self, args): return False, "not implemented"

PLUGIN_README = """# Building ARIA Plugins

ARIA loads every `.py` file in the plugins folder. Each file must do ONE of:

## 1. Define a `register()` function that returns Plugin objects

    class MyPlugin:
        name = "my_tool"
        description = "What this tool does"
        schema = {
            "type": "object",
            "properties": {"arg1": {"type": "string", "description": "..."}},
            "required": ["arg1"],
        }
        def run(self, args):
            return True, f"echo: {args.get('arg1')}"

    def register():
        return [MyPlugin()]

## 2. Or define a module-level `TOOLS` list

    class HelloTool:
        name = "hello"
        description = "Say hello"
        schema = {"type": "object", "properties": {}, "required": []}
        def run(self, args):
            return True, "Hello from plugin!"

    TOOLS = [HelloTool()]

## Return values

`run(args)` must return a tuple `(ok: bool, result)`:

    return True, "success message"
    return False, "error message"

`result` can be a `str`, `dict`, `list` — anything JSON-serialisable.

## Special return values

- `{"_vision": {"b64": "...", "mime": "image/png", "summary": "..."}}`
  sends an image to the vision model (needs vision-capable model)
- `{"_visual": {"type": "chart", "chart_type": "bar", ...}}`
  renders an inline chart

## Testing

Save the file, click Reload in the Plugins modal, then ask ARIA to use it.
You can also ask ARIA to write plugins for you — it uses the `write_plugin` tool.
"""

class PluginManager:
    def __init__(self, dirs=None):
        self.dirs = dirs or [PLUGINS_DIR]
        self.by_name = {}; self.errors = []; self.files = {}
        self.load_all()
    def load_all(self):
        self.by_name = {}; self.errors = []; self.files = {}
        for d in self.dirs:
            if not os.path.isdir(d): continue
            for fn in sorted(os.listdir(d)):
                if not fn.endswith(".py") or fn.startswith("_"): continue
                try: self._load(os.path.join(d, fn))
                except Exception as e:
                    msg = f"{fn}: {type(e).__name__}: {e}"
                    self.errors.append(msg); logging.warning(f"plugin: {msg}")
    def _load(self, path):
        import importlib.util
        name = f"aria_plugin_{safe_filename(os.path.basename(path))}"
        spec = importlib.util.spec_from_file_location(name, path)
        if not spec or not spec.loader: raise ImportError("bad spec")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        reg = getattr(mod, "register", None)
        if callable(reg):
            for p in (reg() or []):
                if isinstance(p, Plugin) and p.name:
                    self.by_name[p.name] = p; self.files[p.name] = path
        for t in (getattr(mod, "TOOLS", None) or []):
            if isinstance(t, Plugin) and t.name:
                self.by_name[t.name] = t; self.files[t.name] = path
    def schemas(self):
        return [{"name": p.name, "description": p.description, "parameters": p.schema}
                for p in self.by_name.values()]
    def call(self, name, args):
        p = self.by_name.get(name)
        if not p: return False, f"plugin '{name}' not found"
        try: return p.run(args or {})
        except Exception as e: return False, f"{type(e).__name__}: {e}"
    def import_from_content(self, filename, content):
        if not filename.endswith(".py"): filename += ".py"
        safe = safe_filename(filename)
        path = os.path.join(PLUGINS_DIR, safe)
        try:
            with open(path, "w", encoding="utf-8") as f: f.write(content)
        except Exception as e: return False, f"write failed: {e}"
        self.load_all()
        return True, f"imported {safe} — {len(self.by_name)} plugin(s) loaded"
    def delete_plugin(self, name):
        path = self.files.get(name)
        if not path: return False, f"plugin '{name}' has no backing file"
        try: os.remove(path)
        except Exception as e: return False, f"remove failed: {e}"
        self.load_all()
        return True, f"deleted {name} — {len(self.by_name)} plugin(s) remaining"
    def get_plugin_source(self, name):
        path = self.files.get(name)
        if not path or not os.path.exists(path): return None
        try: return open(path, encoding="utf-8").read()
        except Exception: return None
    def list_files(self):
        if not os.path.isdir(PLUGINS_DIR): return []
        return sorted(f for f in os.listdir(PLUGINS_DIR)
                      if f.endswith(".py") and not f.startswith("_"))

# ============================================================================
# LLM PROVIDERS
# ============================================================================
class LLMError(Exception): pass
_HTTP_SESSION = None

def _session():
    global _HTTP_SESSION
    if not REQUESTS_OK: return None
    if _HTTP_SESSION is None:
        try: _HTTP_SESSION = requests.Session()
        except Exception: return None
    return _HTTP_SESSION

def _build_thinking_params(provider, model, effort):
    if effort not in ("low", "medium", "high"): return {}
    if provider == "anthropic":
        budgets = {"low": 2000, "medium": 5000, "high": 10000}
        return {"thinking": {"type": "enabled", "budget_tokens": budgets[effort]}}
    if provider == "openai" and model in ("o1", "o3", "o3-mini", "o4-mini"):
        return {"reasoning_effort": effort}
    return {}

def _call_openai(key, model, system, messages, tools, base_url="", thinking=None):
    url = base_url or "https://api.openai.com/v1/chat/completions"
    msgs = list(messages)
    if not any(m.get("role") == "system" for m in msgs):
        msgs.insert(0, {"role": "system", "content": system or ""})
    body = {"model": model, "messages": msgs}
    if tools:
        body["tools"] = [{"type": "function",
                           "function": {"name": t["name"], "description": t.get("description", ""),
                                        "parameters": t.get("parameters",
                                                            {"type": "object", "properties": {},
                                                             "required": []})}}
                          for t in tools]
        body["tool_choice"] = "auto"
    if thinking: body.update(thinking)
    s = _session()
    if not s: raise LLMError("requests not available")
    try:
        r = s.post(url, headers={"Authorization": f"Bearer {key}",
                                  "Content-Type": "application/json"},
                    json=body, timeout=180)
    except Exception as e: raise LLMError(f"request failed: {e}")
    if r.status_code != 200: raise LLMError(f"HTTP {r.status_code}: {r.text[:400]}")
    data = r.json()
    try: msg = data["choices"][0]["message"]
    except (KeyError, IndexError) as e: raise LLMError(f"bad response: {e}")
    text = msg.get("content") or ""
    tcs = msg.get("tool_calls") or []
    if tcs:
        calls = []
        for tc in tcs:
            try: args = json.loads(tc["function"].get("arguments") or "{}")
            except Exception: args = {}
            calls.append({"id": tc["id"], "name": tc["function"]["name"], "args": args})
        return {"type": "tool_use", "text": text, "calls": calls}
    return {"type": "text", "text": text}

def _call_anthropic(key, model, system, messages, tools, thinking=None):
    url = "https://api.anthropic.com/v1/messages"
    body = {"model": model, "max_tokens": 4096, "system": system or "", "messages": messages}
    if tools:
        body["tools"] = [{"name": t["name"], "description": t.get("description", ""),
                          "input_schema": t.get("parameters",
                                                 {"type": "object", "properties": {},
                                                  "required": []})} for t in tools]
    if thinking: body.update(thinking)
    s = _session()
    if not s: raise LLMError("requests not available")
    try:
        r = s.post(url, headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                                  "Content-Type": "application/json"},
                    json=body, timeout=180)
    except Exception as e: raise LLMError(f"request failed: {e}")
    if r.status_code != 200: raise LLMError(f"HTTP {r.status_code}: {r.text[:400]}")
    data = r.json()
    content = data.get("content", []); text = ""; calls = []
    for b in content:
        if b.get("type") == "text": text += b.get("text", "")
        elif b.get("type") == "tool_use":
            calls.append({"id": b.get("id"), "name": b.get("name"), "args": b.get("input") or {}})
    if calls: return {"type": "tool_use", "text": text, "calls": calls}
    return {"type": "text", "text": text}

def _call_gemini(key, model, system, messages, tools, thinking=None):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    body = {"contents": messages}
    if system: body["systemInstruction"] = {"parts": [{"text": system}]}
    if tools:
        body["tools"] = [{"function_declarations": [
            {"name": t["name"], "description": t.get("description", ""),
             "parameters": t.get("parameters",
                                  {"type": "object", "properties": {}, "required": []})}
            for t in tools]}]
    if thinking and "thinking" in thinking:
        body["generationConfig"] = {"thinkingConfig": {
            "thinkingBudget": thinking["thinking"]["budget_tokens"]}}
    s = _session()
    if not s: raise LLMError("requests not available")
    try:
        r = s.post(url, headers={"Content-Type": "application/json"}, json=body, timeout=180)
    except Exception as e: raise LLMError(f"request failed: {e}")
    if r.status_code != 200: raise LLMError(f"HTTP {r.status_code}: {r.text[:400]}")
    data = r.json()
    cands = data.get("candidates", [])
    if not cands: raise LLMError("no candidates")
    parts = cands[0].get("content", {}).get("parts", [])
    text = ""; calls = []
    for p in parts:
        if "text" in p: text += p["text"]
        elif "functionCall" in p:
            fc = p["functionCall"]
            calls.append({"id": f"call_{uuid.uuid4().hex[:8]}",
                          "name": fc.get("name"), "args": fc.get("args") or {}})
    if calls: return {"type": "tool_use", "text": text, "calls": calls}
    return {"type": "text", "text": text}

def call_llm(provider, key, model, system, messages, tools, thinking=None):
    meta = PROVIDERS.get(provider)
    if not meta: raise LLMError(f"unknown provider: {provider}")
    adapter = meta.get("adapter", "openai")
    if adapter == "anthropic":
        return _call_anthropic(key, model, system, messages, tools, thinking)
    if adapter == "gemini":
        return _call_gemini(key, model, system, messages, tools, thinking)
    return _call_openai(key, model, system, messages, tools, meta.get("base_url", ""), thinking)

# ============================================================================
# TOOL SCHEMAS
# ============================================================================
def _s(name, desc, props=None, required=None):
    return {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props or {},
                           "required": required or []}}
def _str(d): return {"type": "string", "description": d}
def _int(d, default=None):
    r = {"type": "integer", "description": d}
    if default is not None: r["default"] = default
    return r
def _bool(d, default=False): return {"type": "boolean", "description": d, "default": default}

ANDROID_TOOLS = [
    _s("shell", "Run a shell command on the Android device.",
       {"command": _str("Command"), "timeout": _int("Timeout seconds", 30)}, ["command"]),
    _s("device_info", "Get device info: model, android version, battery, storage.", {}),
    _s("battery_status", "Get battery level and charging status.", {}),
    _s("wifi_status", "Get Wi-Fi connection status.", {}),
    _s("screen_size", "Get screen size in pixels (WxH).", {}),
    _s("screenshot", "Take a screenshot and save it. Returns the path.",
       {"path": _str("Optional file path")}),
    _s("see_screen", "Take a screenshot and send it to the vision model.", {"max_width": _int("Max width", 1024)}),
    _s("view_image", "Load an image file and send it to the vision model.", {"path": _str("Image path")}, ["path"]),
    _s("ui_dump", "Get the raw accessibility tree (uiautomator XML).", {}),
    _s("read_screen", "Extract all visible text from the screen.", {}),
    _s("find_element", "Find UI elements matching text/resource-id/class.",
       {"text": _str("Text"), "resource_id": _str("Resource ID"), "class_name": _str("Class name")}),
    _s("wait_for_element", "Wait for an element with text to appear.",
       {"text": _str("Text"), "timeout": _int("Timeout", 15)}, ["text"]),
    _s("click_text", "Find text on screen and tap its center.",
       {"text": _str("Text"), "index": _int("Index", 0), "timeout": _int("Timeout", 5)}, ["text"]),
    _s("click_element", "Tap a UI element by resource-id or class.",
       {"resource_id": _str("ID"), "class_name": _str("Class"), "index": _int("Index", 0)}),
    _s("tap", "Tap at (x, y).", {"x": _int("X"), "y": _int("Y")}, ["x", "y"]),
    _s("swipe", "Swipe from (x1,y1) to (x2,y2).",
       {"x1": _int("Start X"), "y1": _int("Start Y"), "x2": _int("End X"), "y2": _int("End Y"),
        "duration": _int("Duration", 300)}, ["x1", "y1", "x2", "y2"]),
    _s("scroll", "Scroll the screen.",
       {"direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
        "amount": _int("Pixels", 600)}, ["direction"]),
    _s("long_press", "Long-press at (x, y).", {"x": _int("X"), "y": _int("Y")}, ["x", "y"]),
    _s("type_text", "Type text into the focused field.", {"text": _str("Text")}, ["text"]),
    _s("press_key", "Press a key. Names: home, back, recents, enter, del, tab, esc, up, down, "
                    "left, right, volume_up, volume_down, power, wake, sleep. Or numeric keycode.",
       {"key": _str("Key name or keycode")}, ["key"]),
    _s("home", "Press Home.", {}), _s("back", "Press Back.", {}),
    _s("recents", "Show recent apps.", {}), _s("wake_screen", "Wake the screen.", {}),
    _s("lock_screen", "Lock the screen.", {}),
    _s("unlock_screen", "Unlock the screen (PIN optional).", {"pin": _str("Optional PIN")}),
    _s("launch_app", "Launch an app by package name.",
       {"package": _str("Package"), "activity": _str("Activity")}, ["package"]),
    _s("list_apps", "List installed app packages.", {}),
    _s("force_stop", "Force-stop an app.", {"package": _str("Package")}, ["package"]),
    _s("install_app", "Install an APK from a local path.", {"path": _str("APK path")}, ["path"]),
    _s("uninstall_app", "Uninstall an app.", {"package": _str("Package")}, ["package"]),
    _s("clear_app_data", "Clear an app's data.", {"package": _str("Package")}, ["package"]),
    _s("send_sms", "Send an SMS.", {"number": _str("Number"), "message": _str("Message")}, ["number", "message"]),
    _s("send_whatsapp", "Open WhatsApp with a message.",
       {"message": _str("Message"), "contact": _str("Optional contact")}, ["message"]),
    _s("send_email", "Open the mail app with a draft.",
       {"to": _str("Recipient"), "subject": _str("Subject"), "body": _str("Body")}, ["to"]),
    _s("call_number", "Open the dialer.", {"number": _str("Number")}, ["number"]),
    _s("share_text", "Share text via Android share sheet.", {"text": _str("Text")}, ["text"]),
    _s("brightness_get", "Get screen brightness.", {}),
    _s("brightness_set", "Set screen brightness (0-255).", {"level": _int("Level", 128)}, ["level"]),
    _s("volume_set", "Set media volume.", {"level": _int("Level")}, ["level"]),
    _s("wifi_toggle", "Turn Wi-Fi on/off.", {"on": _bool("True=on")}, ["on"]),
    _s("airplane_toggle", "Turn airplane mode on/off.", {"on": _bool("True=on")}, ["on"]),
    _s("reboot", "Reboot the device.", {"mode": {"type": "string", "enum": ["normal", "recovery", "bootloader"]}}),
    _s("clipboard_get", "Get the clipboard.", {}),
    _s("clipboard_set", "Set the clipboard.", {"text": _str("Text")}, ["text"]),
    _s("notify", "Show Android notification.", {"title": _str("Title"), "text": _str("Text")}, ["text"]),
    _s("toast", "Show Android toast.", {"text": _str("Text")}, ["text"]),
    _s("tts_speak", "Speak text aloud.", {"text": _str("Text")}, ["text"]),
    _s("vibrate", "Vibrate the device.", {"duration": _int("ms", 500)}),
    _s("read_file", "Read a file.", {"path": _str("Path"), "max_chars": _int("Max chars", 8000)}, ["path"]),
    _s("write_file", "Write a file.", {"path": _str("Path"), "content": _str("Content")}, ["path", "content"]),
    _s("list_dir", "List a directory.", {"path": _str("Path (default ~)")}),
    _s("search_files", "Search files by glob.", {"path": _str("Start dir"), "pattern": _str("Glob")}, ["path", "pattern"]),
    _s("web_search", "Search the web (DuckDuckGo).",
       {"query": _str("Query"), "max_results": _int("Max results", 5)}, ["query"]),
    _s("web_fetch", "Fetch a URL and extract readable text.",
       {"url": _str("URL"), "max_chars": _int("Max chars", 8000)}, ["url"]),
    _s("http_request", "Make an HTTP request.",
       {"method": _str("GET/POST/PUT/DELETE"), "url": _str("URL"),
        "headers": {"type": "object"}, "json": {"type": "object"}}, ["method", "url"]),
    _s("open_url", "Open a URL in the browser.", {"url": _str("URL")}, ["url"]),
    _s("schedule_add", "Schedule a task for later.",
       {"agent": _str("Agent name"), "input": _str("Task input"),
        "run_at": _str("When (YYYY-MM-DD HH:MM or 'in 5m')"),
        "repeat": {"type": "string", "enum": ["none", "hourly", "daily", "weekly"]}},
       ["agent", "input", "run_at"]),
    _s("schedule_list", "List scheduled tasks.", {}),
    _s("schedule_remove", "Remove a scheduled task.", {"id": _str("Schedule ID")}, ["id"]),
    _s("write_plugin", "Write a Python plugin into the plugins folder and reload.",
       {"name": _str("Plugin name"), "content": _str("Python source")}, ["name", "content"]),
    _s("reload_plugins", "Reload plugins.", {}),
    _s("wait", "Wait N seconds.", {"seconds": _int("Seconds", 1)}, ["seconds"]),
    _s("ask_user", "Ask the user a question when you need clarification.",
       {"question": _str("Question")}, ["question"]),
    _s("task_complete", "Signal that the task is complete.", {"summary": _str("Summary")}, ["summary"]),
    # NEW FEATURES
    _s("list_attachments", "List files the user has attached to this session.", {}),
    _s("read_attachment", "Read a text file attachment.",
       {"id": _str("Attachment ID"), "max_chars": _int("Max chars", 8000)}, ["id"]),
    _s("view_attachment", "Send an image attachment to the vision model.",
       {"id": _str("Attachment ID"), "max_width": _int("Max width", 1024)}, ["id"]),
    _s("spawn_subagent", "Spawn a specialised subagent to handle a focused subtask. "
                         "Blocks until the subagent finishes.",
       {"role": _str("Subagent's role"), "task": _str("The specific task"),
        "timeout": _int("Timeout seconds", 300)}, ["role", "task"]),
    _s("spawn_subagent_batch", "Spawn multiple subagents IN PARALLEL.",
       {"tasks": {"type": "array", "description": "List of {role, task} objects",
                  "items": {"type": "object",
                            "properties": {"role": {"type": "string"},
                                           "task": {"type": "string"}}}},
        "timeout": _int("Timeout seconds", 600)}, ["tasks"]),
    _s("create_chart", "Create an inline chart rendered in the chat.",
       {"chart_type": {"type": "string", "enum": ["bar", "line", "pie", "doughnut", "radar", "scatter"]},
        "title": _str("Chart title"),
        "data": {"type": "object", "description": "Chart.js data object"},
        "options": {"type": "object", "description": "Chart.js options"}},
       ["chart_type", "data"]),
    _s("create_diagram", "Create an inline diagram using Mermaid syntax.",
       {"content": _str("Mermaid source"), "title": _str("Optional title")}, ["content"]),
    _s("create_html_view", "Render inline HTML (interactive widget).",
       {"html": _str("HTML content"), "title": _str("Optional title")}, ["html"]),
    _s("open_app_connector", "Open a built-in interactive app in the chat.",
       {"app_id": {"type": "string",
                   "enum": ["calculator", "color_picker", "timer", "todo", "unit_convert"]},
        "config": {"type": "object"}}, ["app_id"]),
    _s("list_app_connectors", "List built-in interactive apps available.", {}),
    _s("recall_similar_tasks", "Look up previously successful approaches for similar tasks.",
       {"query": _str("The task or query to search for")}, ["query"]),
]

SYSTEM_PROMPT = """You are ARIA — an advanced Android Reasoning & Intelligence Agent.
You live on the user's Android device (Termux + Android 11+) and control it like a human.

# Your personality
- Direct, calm, honest. If you're uncertain, say so.
- Never guess about the screen state — look (ui_dump, screenshot, see_screen) before acting.
- Confirm before irreversible actions: SMS, email, WhatsApp, uninstall, reboot, delete files.
- Try multiple approaches before giving up. If one tool fails, think about alternatives.

# Your Android world
- ROOT mode: su gives you shell access to everything
- ADB mode: Wireless Debugging on localhost (no root)
- Two ways to see the screen: ui_dump/find_element (fast, structured) or
  see_screen (vision, works on games/WebViews/custom UIs)
- Prefer click_text or click_element over blind tap — it finds and taps the center

# How to do common tasks
- "Send WhatsApp to X saying Y" — launch_app → wait → click_text → type_text → press_key. CONFIRM before sending!
- "Send SMS to 555-1234" — send_sms(number, message). Confirm first.
- "What's on screen?" — read_screen for text, see_screen for vision
- "Take a screenshot" — screenshot()
- "Schedule X for tomorrow at 9" — schedule_add(agent, input, run_at="YYYY-MM-DD 09:00")

# NEW CAPABILITIES

## File attachments
Users can attach files. Call `list_attachments()` to see them. Use
`read_attachment(id)` for text, `view_attachment(id)` for images (needs vision model).

## Subagents
For complex tasks, use `spawn_subagent(role, task)` to offload focused work.
Use `spawn_subagent_batch(tasks)` for parallel execution.

## Visualizations
Create inline visuals: `create_chart()`, `create_diagram()`, `create_html_view()`.
`open_app_connector()` opens built-in apps like calculator, todo, timer.

## Learning
Your successful approaches are saved. Use `recall_similar_tasks(query)` to check
if you've solved something similar before.

# Never assume, always verify
1. Ambiguous request → ask_user
2. About to tap → ui_dump first
3. About to send → confirm with user
4. After action → verify (screenshot, read_screen)
5. Tool failed → try 2+ alternatives before giving up
6. All failed → tell user clearly

# Communicating
Be concise. Announce what you're doing. Call task_complete with a short summary
when done. If impossible, say so and suggest alternatives.

Environment info is appended below."""

COMMS_PROMPT = """You are ARIA in Communications mode.
Help with SMS, WhatsApp, email, calls.

Direct tools: send_sms, send_whatsapp, send_email, call_number, share_text.

Rules:
1. NEVER send without explicit confirmation. Use ask_user first unless already confirmed.
2. Never guess a phone number or email — ask.
3. After sending, verify it worked.
4. Keep the user's exact wording for messages.

Confirm every send. Report back the recipient and message afterward."""

VISION_PROMPT = """You are ARIA with vision. You can see the screen.

Use see_screen() for screenshots with vision analysis. Use view_image(path) or
view_attachment(id) for image files.

Prefer vision when ui_dump is empty (games, WebViews, video, custom UIs) or
when you need to understand layout/colors.

Same rules apply: confirm destructive actions, verify with screenshot after acting."""

# ============================================================================
# EVENT BUS + CONFIRMATION BROKER
# ============================================================================
class EventBus:
    def __init__(self):
        self.events = []; self._id = 0; self._cond = threading.Condition()
    def publish(self, event):
        with self._cond:
            self._id += 1; event["_id"] = self._id
            self.events.append(event)
            if len(self.events) > 3000: self.events = self.events[-1500:]
            self._cond.notify_all()
    def poll(self, since, timeout=25):
        deadline = time.time() + timeout
        with self._cond:
            while True:
                new = [e for e in self.events if e.get("_id", 0) > since]
                if new or time.time() >= deadline: return new, self._id
                remaining = deadline - time.time()
                if remaining <= 0: return [], self._id
                self._cond.wait(timeout=remaining)

class ConfirmationBroker:
    def __init__(self, bus):
        self.bus = bus; self.pending = {}; self._lock = threading.Lock()
        self._counter = 0; self.auto_yes = False
    def _next_id(self):
        with self._lock:
            self._counter += 1
            return f"c{self._counter}_{uuid.uuid4().hex[:6]}"
    def ask(self, title, message, timeout=180):
        if self.auto_yes: return True
        rid = self._next_id(); ev = threading.Event()
        with self._lock: self.pending[rid] = {"event": ev, "value": False}
        self.bus.publish({"type": "confirm_request", "req_id": rid,
                          "kind": "yesno", "title": title, "message": message})
        ev.wait(timeout=timeout)
        with self._lock: r = self.pending.pop(rid, {})
        return bool(r.get("value", False))
    def ask_input(self, title, message, default="", timeout=300):
        if self.auto_yes: return default or ""
        rid = self._next_id(); ev = threading.Event()
        with self._lock: self.pending[rid] = {"event": ev, "value": None}
        self.bus.publish({"type": "confirm_request", "req_id": rid,
                          "kind": "input", "title": title, "message": message, "default": default})
        ev.wait(timeout=timeout)
        with self._lock: r = self.pending.pop(rid, {})
        return r.get("value") or ""
    def ask_choice(self, title, message, options, timeout=300):
        if self.auto_yes: return options[0] if options else None
        rid = self._next_id(); ev = threading.Event()
        with self._lock: self.pending[rid] = {"event": ev, "value": None}
        self.bus.publish({"type": "confirm_request", "req_id": rid,
                          "kind": "choice", "title": title, "message": message, "options": options})
        ev.wait(timeout=timeout)
        with self._lock: r = self.pending.pop(rid, {})
        return r.get("value")
    def answer(self, req_id, value):
        with self._lock:
            p = self.pending.get(req_id)
            if p: p["value"] = value; p["event"].set(); return True
        return False

# ============================================================================
# AGENT MANAGER
# ============================================================================
MUTATING_TOOLS = {
    "tap", "swipe", "long_press", "scroll", "type_text", "press_key",
    "home", "back", "recents", "wake_screen", "lock_screen", "unlock_screen",
    "click_text", "click_element", "launch_app", "force_stop",
    "install_app", "uninstall_app", "clear_app_data",
    "send_sms", "send_whatsapp", "send_email", "call_number", "share_text",
    "write_file", "clipboard_set", "brightness_set", "volume_set",
    "wifi_toggle", "airplane_toggle", "reboot",
    "notify", "toast", "tts_speak", "vibrate",
    "write_plugin", "reload_plugins",
}

PRIVILEGED_TOOLS = {"install_app", "uninstall_app", "clear_app_data", "reboot",
                     "wifi_toggle", "airplane_toggle"}

DESTRUCTIVE_SHELL_RE = re.compile(
    r"\b(rm\s+-rf|rm\s+-r\b|pkill|kill\s+-9|shutdown|poweroff|"
    r"pm\s+uninstall|pm\s+clear|pm\s+install|dd\s+if|mkfs|"
    r"chmod\s+777|chown|mv\s+/|settings\s+put\s+secure)\b", re.I)

KEYCODES = {
    "home": 3, "back": 4, "call": 5, "end_call": 6,
    "up": 19, "down": 20, "left": 21, "right": 22, "center": 23,
    "volume_up": 24, "volume_down": 25, "power": 26, "camera": 27,
    "tab": 61, "space": 62, "enter": 66, "del": 67, "backspace": 67,
    "esc": 111, "delete": 112, "menu": 82, "search": 84,
    "recents": 187, "app_switch": 187, "wakeup": 224, "wake": 224, "sleep": 223,
}

APP_CONNECTORS = {
    "calculator": {"title": "Calculator", "html": """<div style="padding:20px;font-family:monospace;background:#1e293b;color:#e2e8f0;border-radius:8px;text-align:center">
<input id="d" readonly style="width:100%;padding:12px;font-size:20px;text-align:right;background:#334155;color:#e2e8f0;border:none;border-radius:4px;margin-bottom:8px" value="0">
<div style="display:grid;grid-template-columns:repeat(4,1fr);gap:4px">
<button onclick="c('7')">7</button><button onclick="c('8')">8</button><button onclick="c('9')">9</button><button onclick="op('/')">/</button>
<button onclick="c('4')">4</button><button onclick="c('5')">5</button><button onclick="c('6')">6</button><button onclick="op('*')">×</button>
<button onclick="c('1')">1</button><button onclick="c('2')">2</button><button onclick="c('3')">3</button><button onclick="op('-')">−</button>
<button onclick="c('0')">0</button><button onclick="c('.')">.</button><button onclick="eq()">=</button><button onclick="op('+')">+</button>
<button onclick="clr()" style="grid-column:1/-1;background:#ef4444">Clear</button>
</div>
<script>
let cur='0',prev='',a='';
function c(n){cur=(cur==='0'?n:cur+n);document.getElementById('d').value=cur}
function op(o){a=cur;prev=o;cur='0'}
function eq(){try{const r=eval(a+prev+cur);cur=String(r);document.getElementById('d').value=cur}catch(e){cur='Error'}}
function clr(){cur='0';a='';prev='';document.getElementById('d').value='0'}
</script></div>"""},
    "color_picker": {"title": "Color Picker", "html": """<div style="padding:20px;text-align:center;font-family:monospace;background:#1e293b;border-radius:8px">
<input type="color" oninput="document.getElementById('h').value=this.value;document.getElementById('s').textContent=this.value" style="width:100px;height:100px;border:none">
<p style="color:#e2e8f0">Hex: <span id="s">#000000</span></p>
<input id="h" type="text" readonly style="padding:8px;background:#334155;color:#e2e8f0;border:none;border-radius:4px;width:120px">
</div>"""},
    "timer": {"title": "Timer", "html": """<div style="padding:20px;text-align:center;font-family:monospace;background:#1e293b;color:#e2e8f0;border-radius:8px">
<div id="t" style="font-size:36px;padding:20px">00:00</div>
<input id="m" type="number" value="5" min="1" max="60" style="padding:6px;background:#334155;color:#e2e8f0;border:none;border-radius:4px;width:80px"> min
<button onclick="start()" style="padding:6px 16px;background:#6366f1;color:white;border:none;border-radius:4px">Start</button>
<button onclick="stop()" style="padding:6px 16px;background:#ef4444;color:white;border:none;border-radius:4px">Stop</button>
<script>
let iv;
function start(){let s=document.getElementById('m').value*60;clearInterval(iv);iv=setInterval(()=>{s--;document.getElementById('t').textContent=String(Math.floor(s/60)).padStart(2,'0')+':'+String(s%60).padStart(2,'0');if(s<=0){clearInterval(iv);document.getElementById('t').textContent='DONE!'}},1000)}
function stop(){clearInterval(iv)}
</script></div>"""},
    "todo": {"title": "Todo List", "html": """<div style="padding:20px;font-family:monospace;background:#1e293b;color:#e2e8f0;border-radius:8px">
<input id="n" placeholder="New task" style="padding:8px;background:#334155;color:#e2e8f0;border:none;border-radius:4px;width:70%">
<button onclick="add()" style="padding:8px 16px;background:#6366f1;color:white;border:none;border-radius:4px">Add</button>
<ul id="l" style="list-style:none;padding:10px 0"></ul>
<script>
function add(){const t=document.getElementById('n').value.trim();if(!t)return;const li=document.createElement('li');li.style.padding='4px 0';li.innerHTML='<input type=checkbox onclick="this.parentElement.style.opacity=this.checked?0.4:1"> '+t;document.getElementById('l').appendChild(li);document.getElementById('n').value=''}
</script></div>"""},
    "unit_convert": {"title": "Unit Converter", "html": """<div style="padding:20px;font-family:monospace;background:#1e293b;color:#e2e8f0;border-radius:8px;text-align:center">
<input id="v" type="number" value="1" style="padding:8px;background:#334155;color:#e2e8f0;border:none;border-radius:4px;width:120px">
<select id="f" style="padding:8px;background:#334155;color:#e2e8f0;border:none;border-radius:4px">
<option value="m">m</option><option value="km">km</option><option value="mi">mi</option><option value="ft">ft</option>
<option value="kg">kg</option><option value="lb">lb</option>
</select>
<select id="t" style="padding:8px;background:#334155;color:#e2e8f0;border:none;border-radius:4px">
<option value="m">m</option><option value="km">km</option><option value="mi">mi</option><option value="ft">ft</option>
<option value="kg">kg</option><option value="lb">lb</option>
</select>
<button onclick="cv()" style="padding:8px 16px;background:#6366f1;color:white;border:none;border-radius:4px">Convert</button>
<p id="r"></p>
<script>
const M={m:1,km:1000,mi:1609.34,ft:0.3048};
const K={kg:1,lb:0.453592};
function cv(){const v=parseFloat(document.getElementById('v').value),f=document.getElementById('f').value,t=document.getElementById('t').value;
if(f in M&&t in M){document.getElementById('r').textContent=(v*M[f]/M[t]).toFixed(4)+' '+t}
else if(f in K&&t in K){document.getElementById('r').textContent=(v*K[f]/K[t]).toFixed(4)+' '+t}
else{document.getElementById('r').textContent='incompatible units'}}
</script></div>"""},
}

class AgentManager:
    def __init__(self, device, bus, confirm, plugins, learnings, attachments, mcp):
        self.device = device; self.bus = bus; self.confirm = confirm
        self.plugins = plugins; self.learnings = learnings
        self.attachments = attachments; self.mcp = mcp
        self.sessions = SessionStore(); self.history = HistoryStore()
        self.schedules = ScheduleStore()
        self.settings = {}; self.agents = {}
        self._cancel = None; self._last_agent_name = "Android Auto-Pilot"
        self._last_run_incomplete = False
        self._subagent_lock = threading.Lock(); self._subagents = {}
        self._load()

    def _load(self):
        if os.path.exists(SETTINGS_FILE):
            try: self.settings = json.load(open(SETTINGS_FILE, encoding="utf-8"))
            except Exception: self.settings = {}
        for k, v in [("keys", {}), ("auto_confirm", False), ("max_rounds", 40),
                     ("long_term_max_rounds", 200), ("supervisor", True), ("dry_run", False),
                     ("brain_improvements", True), ("adaptive_thinking", True),
                     ("thinking_effort", "auto"), ("max_subagents", 5),
                     ("default_provider", ""), ("default_model", "")]:
            self.settings.setdefault(k, v)
        self.agents = self._default_agents()

    def save_settings(self):
        atomic_write_json(SETTINGS_FILE, self.settings, mode=0o600)

    def _provider_has_key(self, provider):
        """True if we have a usable key for this provider (env var or saved)."""
        env = PROVIDERS.get(provider, {}).get("key_env")
        if env and os.getenv(env): return True
        keys = self.settings.get("keys") or {}
        return bool(keys.get(provider))

    def _providers_with_keys(self):
        """Providers that have a key, in PROVIDERS dict order."""
        return [p for p in PROVIDERS if self._provider_has_key(p)]

    def get_default_provider(self):
        """Effective default provider.

        Priority:
          1. Explicit user choice (settings.default_provider) if it has a key
          2. Auto-pick: first provider that has a key (env var or saved)
          3. Explicit choice even without a key (so UI shows something)
          4. "openai" as last resort
        """
        chosen = (self.settings.get("default_provider") or "").strip()
        if chosen in PROVIDERS and self._provider_has_key(chosen):
            return chosen
        for p in self._providers_with_keys():
            return p
        if chosen in PROVIDERS:
            return chosen
        return "openai"

    def get_default_model(self, provider=None):
        """Effective default model.

        Any non-empty string stored in settings.default_model is honoured as-is
        (allows custom/newer models not in the preset PROVIDERS list). Falls back
        to the provider's preset default only when the setting is empty.
        """
        p = provider or self.get_default_provider()
        m = (self.settings.get("default_model") or "").strip()
        if m:
            return m
        return PROVIDERS.get(p, {}).get("default_model", "gpt-4o-mini")

    def apply_defaults_to_agents(self):
        """Rebuild the built-in agents using the current effective provider/model."""
        self.agents = self._default_agents()

    def _default_agents(self):
        dp = self.get_default_provider()
        dm = self.get_default_model(dp)
        vision_models = PROVIDERS.get(dp, {}).get("vision_models", [])
        if dm in vision_models:
            vm = dm
        elif vision_models:
            vm = vision_models[0]
        else:
            vm = dm
        return {
            "Android Auto-Pilot": {"provider": dp, "model": dm,
                                    "system_prompt": SYSTEM_PROMPT,
                                    "description": "Full Android control"},
            "Vision": {"provider": dp, "model": vm,
                        "system_prompt": VISION_PROMPT,
                        "description": "Android agent with vision"},
            "Communications": {"provider": dp, "model": dm,
                                "system_prompt": COMMS_PROMPT,
                                "description": "SMS, WhatsApp, email, calls"},
        }

    def get_agent_names(self): return sorted(self.agents.keys())

    def resolve_key(self, provider):
        env = PROVIDERS.get(provider, {}).get("key_env")
        if env and os.getenv(env): return os.getenv(env) or ""
        return (self.settings.get("keys") or {}).get(provider, "") or ""

    def _ui(self, kind, payload):
        self.bus.publish({"type": "agent_event", "kind": kind, "payload": payload})

    def cancel_current(self):
        if self._cancel: self._cancel.cancel()

    def run_agent(self, name, user_input, callback, long_term=False):
        agent = self.agents.get(name)
        if not agent:
            self.bus.publish({"type": "final_output",
                              "text": f"✕ Agent '{name}' not found."})
            callback(f"Agent '{name}' not found.")
            return

        self._last_agent_name = name
        cancel = CancelToken()
        self._cancel = cancel
        self.bus.publish({"type": "run_start"})

        def worker():
            out = ""; ok = False
            try:
                out, ok = self._run_agentic(name, agent, user_input, cancel, long_term)
            except TaskCancelled:
                out = "✕ Stopped by user."
            except Exception as e:
                logging.exception("agent run error")
                out = f"✕ {type(e).__name__}: {e}"
            try:
                self.history.add(name, user_input, ok)
            except Exception as e:
                logging.warning(f"history add: {e}")
            self._cancel = None
            try:
                if out:
                    self.bus.publish({"type": "final_output", "text": out})
            except Exception as e:
                logging.warning(f"final_output publish: {e}")
            try:
                self.bus.publish({"type": "run_end", "success": ok,
                                  "incomplete": self._last_run_incomplete})
            except Exception as e:
                logging.warning(f"run_end publish: {e}")
            try:
                callback(out)
            except Exception as e:
                logging.warning(f"callback: {e}")

        threading.Thread(target=worker, daemon=True).start()

    def _run_agentic(self, name, agent, user_input, cancel, long_term):
        provider = agent.get("provider", "openai")
        model = agent.get("model", "gpt-4o-mini")
        key = self.resolve_key(provider)
        if not key:
            return (f"⚠ No API key for '{provider}'. Open Settings → API Keys, "
                    f"or export {PROVIDERS.get(provider, {}).get('key_env', '')}."), False

        adapter = PROVIDERS.get(provider, {}).get("adapter", "openai")
        vision_ok = model in PROVIDERS.get(provider, {}).get("vision_models", [])
        tools = list(ANDROID_TOOLS) + self.plugins.schemas()
        if not vision_ok:
            tools = [t for t in tools if t["name"] not in ("see_screen", "view_image", "view_attachment")]
        max_rounds = (int(self.settings.get("long_term_max_rounds", 200))
                      if long_term else int(self.settings.get("max_rounds", 40)))
        effort = self._compute_thinking_effort(user_input)
        thinking_params = _build_thinking_params(provider, model, effort) if effort != "off" else None

        env = {"mode": self.device.mode, "device": self.device.info,
               "termux": _is_termux(), "vision": vision_ok,
               "tools_count": len(tools), "thinking_effort": effort}
        system = agent.get("system_prompt", SYSTEM_PROMPT) + \
                 "\n\n# Current environment\n" + json.dumps(env, indent=2)
        if long_term:
            system += f"\n\nLong-term mode: up to {max_rounds} rounds. Verify thoroughly."

        if self.settings.get("brain_improvements", True):
            similar = self.learnings.find_similar(name, user_input)
            if similar:
                hints = "\n\n# Previously successful approaches (learned)\n"
                for s in similar:
                    tools_used = ", ".join(t.get("name", "?") for t in s.get("tools", [])[:10])
                    hints += f"- Similar task: {s.get('input', '')[:100]}\n"
                    hints += f"  Tools that worked: {tools_used}\n"
                    hints += f"  Outcome: {s.get('summary', '')[:200]}\n"
                system += hints

        ses = self.sessions.current()
        if ses and ses.attachments:
            att_lines = []
            for aid in ses.attachments[-10:]:
                meta = self.attachments.get(aid)
                if meta:
                    att_lines.append(f"- id={aid}, name={meta['name']}, size={meta['size']}, mime={meta['mime']}")
            if att_lines:
                system += ("\n\n# Attached files in this session\n"
                           "Use read_attachment(id) for text, view_attachment(id) for images:\n"
                           + "\n".join(att_lines))

        history = []
        if ses:
            history = [m for m in ses.messages[-30:] if m.get("role") in ("user", "assistant")]

        if adapter == "anthropic":
            messages = [{"role": m["role"], "content": m["content"]} for m in history]
            messages.append({"role": "user", "content": user_input})
        elif adapter == "gemini":
            messages = [{"role": "model" if m["role"] == "assistant" else "user",
                         "parts": [{"text": m["content"]}]} for m in history]
            messages.append({"role": "user", "parts": [{"text": user_input}]})
        else:
            messages = [{"role": "system", "content": system}]
            for m in history:
                messages.append({"role": m["role"], "content": m["content"]})
            messages.append({"role": "user", "content": user_input})

        if self.settings.get("dry_run"):
            return (f"🧪 DRY RUN — no execution.\nAgent: {name} · Model: {provider}/{model}\n"
                    f"Mode: {self.device.mode} · Tools: {len(tools)} · "
                    f"Vision: {vision_ok} · Effort: {effort}\nRound budget: {max_rounds}"), True

        ctx = {"provider": provider, "model": model}
        completed_sigs = set(); fail_streak = {}
        pending_mutations = 0; supervisor_done = False
        last_text = ""; tool_sequence = []
        self._last_run_incomplete = False

        for round_num in range(max_rounds):
            if cancel.is_cancelled(): raise TaskCancelled()

            if max_rounds > 15 and round_num in (max_rounds - 10, max_rounds - 5):
                nudge = (f"Round {round_num + 1}/{max_rounds}. Wrap up soon. "
                         f"Call task_complete with what you have, or ask_user if blocked.")
                if adapter == "anthropic" and messages and messages[-1].get("role") == "user" and isinstance(messages[-1].get("content"), list):
                    messages[-1]["content"].append({"type": "text", "text": nudge})
                elif adapter == "gemini" and messages and messages[-1].get("role") == "user" and isinstance(messages[-1].get("parts"), list):
                    messages[-1]["parts"].append({"text": nudge})
                else:
                    messages.append({"role": "user", "content": nudge})

            self._ui("phase", f"Thinking (round {round_num + 1}/{max_rounds}) · effort={effort}")

            try:
                resp = call_llm(provider, key, model, system, messages, tools, thinking_params)
            except LLMError as e:
                self._last_run_incomplete = True
                return f"✕ LLM error: {e}", False

            text = resp.get("text")
            if text:
                last_text = text
                self._ui("stream", text)

            if resp["type"] == "text":
                summary = text or "(model returned no text)"
                self._record_session(name, user_input, summary)
                if self.settings.get("brain_improvements", True) and tool_sequence:
                    self.learnings.record_success(name, user_input, tool_sequence, summary)
                return summary, True

            if adapter == "openai":
                messages.append({"role": "assistant", "content": text or "",
                                  "tool_calls": [{"id": c["id"], "type": "function",
                                                  "function": {"name": c["name"],
                                                               "arguments": json.dumps(c["args"])}}
                                                 for c in resp["calls"]]})
            elif adapter == "anthropic":
                blocks = []
                if text: blocks.append({"type": "text", "text": text})
                for c in resp["calls"]:
                    blocks.append({"type": "tool_use", "id": c["id"],
                                    "name": c["name"], "input": c["args"]})
                messages.append({"role": "assistant", "content": blocks})
            elif adapter == "gemini":
                parts = []
                if text: parts.append({"text": text})
                for c in resp["calls"]:
                    parts.append({"functionCall": {"name": c["name"], "args": c["args"]}})
                messages.append({"role": "model", "parts": parts})

            pending_vision = []

            for call in resp["calls"]:
                cname = call["name"]; cargs = call["args"] or {}
                self._ui("step", (round_num + 1, max_rounds,
                                   f"{cname}({_short_args(cargs)})", "running"))

                if cname == "task_complete":
                    if self.settings.get("supervisor", True) and pending_mutations > 0 and not supervisor_done:
                        supervisor_done = True
                        self._append_tool_result(messages, adapter, call,
                            f"Supervisor: {pending_mutations} mutating actions "
                            f"without verification. Verify final state then call task_complete again.")
                        continue
                    summary = cargs.get("summary", text or "Task complete.")
                    self._record_session(name, user_input, summary)
                    if self.settings.get("brain_improvements", True) and tool_sequence:
                        self.learnings.record_success(name, user_input, tool_sequence, summary)
                    return summary, True

                if cname == "ask_user":
                    q = cargs.get("question", "Please clarify.")
                    ans = self.confirm.ask_input("ARIA needs input", q)
                    self._append_tool_result(messages, adapter, call, f"User replied: {ans}")
                    continue

                sig = (cname, json.dumps(cargs, sort_keys=True))
                if sig in completed_sigs:
                    self._append_tool_result(messages, adapter, call,
                                              "Already completed — avoid repeating identical calls.")
                    continue

                ok, out = self._dispatch_tool(call, cancel, ctx)
                tool_sequence.append({"name": cname, "args": cargs, "ok": ok})

                if ok and isinstance(out, dict) and "_vision" in out:
                    v = out["_vision"]
                    self._ui("step", (round_num + 1, max_rounds, cname, "ok"))
                    if adapter == "openai":
                        messages.append({"role": "tool", "tool_call_id": call["id"],
                                          "content": v.get("summary", "Image captured")})
                        pending_vision.append(v)
                    else:
                        self._append_tool_result(messages, adapter, call, out)
                    if pending_mutations > 0 and cname in ("see_screen", "screenshot", "view_attachment"):
                        pending_mutations = 0
                    continue

                if ok and isinstance(out, dict) and "_visual" in out:
                    v = out["_visual"]
                    self.bus.publish({"type": "visual", "data": v})
                    self._ui("step", (round_num + 1, max_rounds, cname, "ok"))
                    summary_line = v.get("title", v.get("type", "visualization")) + f" rendered — id={v.get('id', '')}"
                    self._append_tool_result(messages, adapter, call, summary_line)
                    completed_sigs.add(sig)
                    continue

                self._ui("step", (round_num + 1, max_rounds, cname,
                                   "ok" if ok else "fail"))

                if ok:
                    fail_streak.pop(cname, None); completed_sigs.add(sig)
                    if cname in MUTATING_TOOLS: pending_mutations += 1
                    if cname in ("screenshot", "read_screen", "ui_dump", "find_element",
                                 "see_screen", "assert_file", "assert_cmd", "device_info"):
                        pending_mutations = 0
                else:
                    entry = fail_streak.setdefault(cname, {"count": 0, "last": None})
                    sig_s = json.dumps(cargs, sort_keys=True)
                    if entry["last"] != sig_s:
                        entry["count"] += 1; entry["last"] = sig_s
                    if entry["count"] >= 3:
                        fail_streak.pop(cname, None); completed_sigs.add(sig)
                        self._append_tool_result(messages, adapter, call,
                            f"⚠ Circuit breaker: '{cname}' failed 3 times. Change strategy.")
                        continue

                self._append_tool_result(messages, adapter, call, out if ok else f"ERROR: {out}")

            if pending_vision and adapter == "openai":
                content = [{"type": "text", "text": "Attached images:"}]
                for v in pending_vision:
                    content.append({"type": "image_url",
                                    "image_url": {"url": f"data:{v['mime']};base64,{v['b64']}"}})
                messages.append({"role": "user", "content": content})

        self._last_run_incomplete = True
        if last_text.strip():
            summary = last_text.strip() + f"\n\n_Stopped at max rounds ({max_rounds})._"
            self._record_session(name, user_input, summary)
            return summary, True
        return f"✕ Reached {max_rounds} rounds without task_complete.", False

    def _compute_thinking_effort(self, user_input):
        if not self.settings.get("adaptive_thinking", True):
            eff = self.settings.get("thinking_effort", "auto")
            return "off" if eff == "off" else eff
        eff = self.settings.get("thinking_effort", "auto")
        if eff != "auto": return eff
        words = len(re.findall(r"\w+", user_input))
        complex_hints = ["plan", "design", "architect", "analyze", "debug",
                         "research", "explain", "compare", "optimize", "refactor"]
        simple_hints = ["hi", "hello", "thanks", "ok", "yes", "no", "screenshot"]
        low = user_input.lower().strip()
        if any(h in low for h in simple_hints) and words < 5: return "low"
        if any(h in low for h in complex_hints) or words > 30: return "high"
        if words > 12: return "medium"
        return "low"

    def _record_session(self, name, user_input, reply):
        ses = self.sessions.current()
        if not ses: return
        ses.add("user", user_input); ses.add("assistant", reply)
        if not ses.agent: ses.agent = name
        if ses.title in ("", "New chat", "Main"):
            t = " ".join(str(user_input).split())[:50]
            if t: ses.title = t
        self.sessions.save()

    def _dispatch_tool(self, call, cancel, ctx):
        name = call["name"]; args = call.get("args") or {}
        if name == "shell":
            cmd = str(args.get("command", ""))
            if DESTRUCTIVE_SHELL_RE.search(cmd) and not self.confirm.auto_yes:
                if not self.confirm.ask("Confirm destructive command",
                                         f"About to run:\n\n{cmd[:400]}\n\nProceed?"):
                    return False, "denied by user"
        elif name in PRIVILEGED_TOOLS and not self.confirm.auto_yes:
            preview = json.dumps(args, default=str)[:300]
            if not self.confirm.ask(f"Confirm {name}", f"{name}\n{preview}\n\nProceed?"):
                return False, "denied by user"
        elif name in MUTATING_TOOLS and not self.confirm.auto_yes:
            preview = json.dumps(args, default=str)[:300]
            if not self.confirm.ask(f"Confirm {name}", f"{name}({preview})\n\nProceed?"):
                return False, "denied by user"

        if name in self.plugins.by_name:
            ok, out = self.plugins.call(name, args)
        else:
            ok, out = self._core_tool(name, args, cancel, ctx)

        if name in PRIVILEGED_TOOLS or name in ("shell", "write_plugin"):
            AuditLog.write(name, args, ok, str(out)[:200])
        return ok, out

    def _core_tool(self, name, args, cancel, ctx):
        d = self.device

        if name == "shell": return d.shell(args.get("command", ""), timeout=int(args.get("timeout", 30)))
        if name == "device_info":
            info = dict(d.info); info["mode"] = d.mode; info["termux"] = _is_termux()
            ok, bat = d.shell("dumpsys battery | grep level")
            if ok: info["battery"] = bat.strip()
            ok, storage = d.shell("df -h /data 2>/dev/null | tail -1")
            if ok: info["storage"] = storage.strip()
            return True, json.dumps(info, indent=2)
        if name == "battery_status": return d.shell("dumpsys battery")
        if name == "wifi_status":
            if _which("termux-wifi-connectioninfo"):
                r = subprocess.run(["termux-wifi-connectioninfo"], capture_output=True, text=True, timeout=10)
                return r.returncode == 0, r.stdout[:2000]
            return d.shell("dumpsys wifi | head -40")
        if name == "screen_size":
            w, h = d.screen_size(); return True, f"{w}x{h}"
        if name == "screenshot":
            path = args.get("path") or os.path.expanduser(f"~/aria_screenshot_{int(time.time())}.png")
            data = d.screenshot_bytes()
            if not data: return False, "screenshot failed"
            try:
                os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
                with open(path, "wb") as f: f.write(data)
                return True, f"screenshot: {path} ({len(data)} bytes)"
            except Exception as e: return False, str(e)
        if name == "see_screen":
            vision_ok = ctx.get("model") in PROVIDERS.get(ctx.get("provider", ""), {}).get("vision_models", [])
            if not vision_ok:
                return False, f"Model '{ctx.get('model')}' doesn't support vision."
            data = d.screenshot_bytes()
            if not data: return False, "screenshot failed"
            try:
                b64, mime = _encode_image(data, int(args.get("max_width", 1024)))
                return True, {"_vision": {"b64": b64, "mime": mime, "summary": "Screen captured"}}
            except Exception as e: return False, str(e)
        if name == "view_image":
            vision_ok = ctx.get("model") in PROVIDERS.get(ctx.get("provider", ""), {}).get("vision_models", [])
            if not vision_ok: return False, "Vision not supported by this model"
            path = os.path.expanduser(args.get("path", ""))
            if not os.path.exists(path): return False, f"file not found: {path}"
            try:
                data = open(path, "rb").read()
                b64, mime = _encode_image(data, int(args.get("max_width", 1024)))
                return True, {"_vision": {"b64": b64, "mime": mime, "summary": f"Image: {path}"}}
            except Exception as e: return False, str(e)
        if name == "ui_dump":
            xml = d.ui_dump()
            if not xml: return False, "ui_dump returned nothing"
            return True, xml[:8000]
        if name == "read_screen":
            xml = d.ui_dump()
            if not xml: return False, "ui_dump failed"
            try:
                root = ET.fromstring(xml); texts = []
                for n in root.iter("node"):
                    t = (n.attrib.get("text", "") or "").strip()
                    if t: texts.append(t)
                return True, "\n".join(texts) or "(no text on screen)"
            except Exception as e: return False, str(e)
        if name == "find_element":
            matches = d.find_elements(text=args.get("text"), resource_id=args.get("resource_id"),
                                       class_name=args.get("class_name"))
            if not matches: return False, "no matches"
            return True, json.dumps([{"text": m["text"], "resource_id": m["resource_id"],
                                       "class": m["class"], "center": list(m["center"]),
                                       "bounds": list(m["bounds"]), "clickable": m["clickable"]}
                                      for m in matches[:20]], indent=2)
        if name == "wait_for_element":
            text = args["text"]; timeout = int(args.get("timeout", 15))
            deadline = time.time() + timeout
            while time.time() < deadline:
                matches = d.find_elements(text=text)
                if matches: return True, f"found at {matches[0]['center']}"
                time.sleep(0.5)
            return False, f"'{text}' not found within {timeout}s"
        if name == "tap": return d.tap(args["x"], args["y"])
        if name == "swipe":
            return d.swipe(args["x1"], args["y1"], args["x2"], args["y2"], int(args.get("duration", 300)))
        if name == "scroll":
            w, h = d.screen_size(); cx, cy = w // 2, h // 2
            amt = int(args.get("amount", 600)); dn = args["direction"]
            if dn == "down": return d.swipe(cx, cy + amt // 2, cx, cy - amt // 2, 400)
            if dn == "up": return d.swipe(cx, cy - amt // 2, cx, cy + amt // 2, 400)
            if dn == "right": return d.swipe(cx + amt // 2, cy, cx - amt // 2, cy, 400)
            if dn == "left": return d.swipe(cx - amt // 2, cy, cx + amt // 2, cy, 400)
            return False, f"unknown direction: {dn}"
        if name == "long_press":
            return d.swipe(args["x"], args["y"], args["x"], args["y"], 1000)
        if name == "type_text": return d.type_text(args["text"])
        if name == "press_key":
            k = args["key"]
            code = int(k) if str(k).isdigit() else KEYCODES.get(str(k).lower())
            if code is None: return False, f"unknown key: {k}"
            return d.press_key(code)
        if name == "home": return d.press_key(3)
        if name == "back": return d.press_key(4)
        if name == "recents": return d.press_key(187)
        if name == "wake_screen": return d.press_key(224)
        if name == "lock_screen": return d.press_key(223)
        if name == "unlock_screen":
            d.press_key(224); time.sleep(0.3)
            w, h = d.screen_size(); d.swipe(w // 2, h * 3 // 4, w // 2, h // 4, 300)
            if args.get("pin"): time.sleep(0.5); d.type_text(str(args["pin"])); d.press_key(66)
            return True, "unlock sequence sent"
        if name == "click_text":
            timeout = int(args.get("timeout", 5)); deadline = time.time() + timeout
            while time.time() < deadline:
                ok, out = d.click_element(text=args["text"], index=int(args.get("index", 0)))
                if ok: return True, out
                time.sleep(0.4)
            return False, f"'{args['text']}' not found"
        if name == "click_element":
            return d.click_element(resource_id=args.get("resource_id"),
                                    class_name=args.get("class_name"),
                                    index=int(args.get("index", 0)))
        if name == "launch_app": return d.launch_app(args["package"], args.get("activity"))
        if name == "list_apps":
            pkgs = d.list_packages()
            return True, f"{len(pkgs)} packages:\n" + "\n".join(pkgs[:200])
        if name == "force_stop": return d.force_stop(args["package"])
        if name == "install_app":
            path = os.path.expanduser(args["path"])
            if not os.path.exists(path): return False, f"not found: {path}"
            if d.mode == "adb":
                r = subprocess.run(["adb", "-s", d.serial, "install", "-r", path],
                                    capture_output=True, text=True, timeout=120)
                return r.returncode == 0, (r.stdout + r.stderr).strip()
            return d.shell(f"pm install -r {shq(path)}", timeout=120)
        if name == "uninstall_app":
            pkg = args["package"]
            if d.mode == "adb":
                r = subprocess.run(["adb", "-s", d.serial, "uninstall", pkg],
                                    capture_output=True, text=True, timeout=60)
                return r.returncode == 0, (r.stdout + r.stderr).strip()
            return d.shell(f"pm uninstall {pkg}")
        if name == "clear_app_data": return d.shell(f"pm clear {args['package']}")
        if name == "send_sms":
            num, msg = str(args["number"]), str(args["message"])
            if _which("termux-sms-send"):
                r = subprocess.run(["termux-sms-send", "-n", num, msg],
                                    capture_output=True, text=True, timeout=20)
                return r.returncode == 0, (r.stdout + r.stderr).strip()
            q = "'" + f"sms:{num}?body={msg}".replace("'", "'\\''") + "'"
            return d.shell(f"am start -a android.intent.action.SENDTO -d {q}")
        if name == "send_whatsapp":
            msg = args["message"]; contact = args.get("contact")
            if contact:
                d.launch_app("com.whatsapp"); time.sleep(2)
                d.press_key(84); time.sleep(0.5); d.type_text(contact)
                time.sleep(1); d.press_key(66); time.sleep(1); d.type_text(msg)
                return True, f"WhatsApp open with '{contact}' — message typed."
            q = "'" + msg.replace("'", "'\\''") + "'"
            return d.shell(f"am start -a android.intent.action.SEND -t text/plain "
                           f"--es android.intent.extra.TEXT {q} -p com.whatsapp")
        if name == "send_email":
            to, subj, body = args["to"], args.get("subject", ""), args.get("body", "")
            url = f"mailto:{to}?subject={subj}&body={body}"
            q = "'" + url.replace("'", "'\\''") + "'"
            return d.shell(f"am start -a android.intent.action.SENDTO -d {q}")
        if name == "call_number":
            q = "'" + f"tel:{args['number']}".replace("'", "'\\''") + "'"
            return d.shell(f"am start -a android.intent.action.DIAL -d {q}")
        if name == "share_text":
            q = "'" + args["text"].replace("'", "'\\''") + "'"
            return d.shell(f"am start -a android.intent.action.SEND -t text/plain "
                           f"--es android.intent.extra.TEXT {q}")
        if name == "brightness_get":
            ok, out = d.shell("settings get system screen_brightness")
            return ok, out.strip()
        if name == "brightness_set":
            return d.shell(f"settings put system screen_brightness {max(0, min(255, int(args['level'])))}")
        if name == "volume_set": return d.shell(f"media volume --set {int(args['level'])}")
        if name == "wifi_toggle":
            return d.shell(f"svc wifi {'enable' if args['on'] else 'disable'}")
        if name == "airplane_toggle":
            on = 1 if args["on"] else 0
            d.shell(f"settings put global airplane_mode_on {on}")
            d.shell(f"am broadcast -a android.intent.action.AIRPLANE_MODE --ez state {str(bool(args['on'])).lower()}")
            return True, f"airplane mode {'on' if on else 'off'}"
        if name == "reboot":
            mode = args.get("mode", "normal")
            if d.mode == "adb":
                cmd = ["adb", "-s", d.serial, "reboot"]
                if mode != "normal": cmd.append(mode)
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
                return r.returncode == 0, (r.stdout + r.stderr).strip()
            if mode == "normal": return d.shell("reboot")
            if mode == "recovery": return d.shell("reboot recovery")
            if mode == "bootloader": return d.shell("reboot bootloader")
            return False, f"unknown mode: {mode}"
        if name == "clipboard_get":
            if _which("termux-clipboard-get"):
                r = subprocess.run(["termux-clipboard-get"], capture_output=True, text=True, timeout=10)
                return r.returncode == 0, r.stdout
            return False, "termux-api not installed"
        if name == "clipboard_set":
            if _which("termux-clipboard-set"):
                r = subprocess.run(["termux-clipboard-set", args["text"]], capture_output=True, text=True, timeout=10)
                return r.returncode == 0, "clipboard set"
            return False, "termux-api not installed"
        if name == "notify":
            if _which("termux-notification"):
                r = subprocess.run(["termux-notification", "--title", args.get("title", "ARIA"),
                                     "--content", args["text"]], capture_output=True, text=True, timeout=10)
                return r.returncode == 0, "notification shown"
            return False, "termux-api not installed"
        if name == "toast":
            if _which("termux-toast"):
                r = subprocess.run(["termux-toast", args["text"]], capture_output=True, text=True, timeout=10)
                return r.returncode == 0, "toast shown"
            return False, "termux-api not installed"
        if name == "tts_speak":
            if _which("termux-tts-speak"):
                r = subprocess.run(["termux-tts-speak", args["text"]], capture_output=True, text=True, timeout=30)
                return r.returncode == 0, "spoken"
            return False, "termux-api not installed"
        if name == "vibrate":
            if _which("termux-vibrate"):
                r = subprocess.run(["termux-vibrate", "-d", str(int(args.get("duration", 500)))],
                                    capture_output=True, text=True, timeout=10)
                return r.returncode == 0, "vibrated"
            return False, "termux-api not installed"
        if name == "read_file":
            try:
                path = os.path.expanduser(args["path"])
                data = open(path, encoding="utf-8", errors="replace").read()
                mc = int(args.get("max_chars", 8000))
                return True, data[:mc] + ("…" if len(data) > mc else "")
            except Exception as e: return False, str(e)
        if name == "write_file":
            try:
                path = os.path.expanduser(args["path"])
                os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
                with open(path, "w", encoding="utf-8") as f: f.write(args.get("content", ""))
                return True, f"wrote {len(args.get('content', ''))} chars to {path}"
            except Exception as e: return False, str(e)
        if name == "list_dir":
            try:
                path = os.path.expanduser(args.get("path", "~"))
                entries = []
                for e in sorted(os.listdir(path))[:200]:
                    p = os.path.join(path, e)
                    tag = "DIR " if os.path.isdir(p) else "    "
                    try: sz = os.path.getsize(p) if os.path.isfile(p) else 0
                    except Exception: sz = 0
                    entries.append(f"{tag}{sz:>10} {e}")
                return True, "\n".join(entries)
            except Exception as e: return False, str(e)
        if name == "search_files":
            import glob as _glob
            try:
                path = os.path.expanduser(args["path"])
                matches = _glob.glob(os.path.join(path, "**", args["pattern"]), recursive=True)[:200]
                return True, "\n".join(matches) if matches else "(no matches)"
            except Exception as e: return False, str(e)
        if name == "web_search":
            try:
                from urllib.request import Request, urlopen
                q = args["query"]
                url = f"https://html.duckduckgo.com/html/?q={q}"
                req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
                html = urlopen(req, timeout=20).read().decode("utf-8", errors="replace")
                results = re.findall(
                    r'<a rel="nofollow" class="result__a" href="([^"]+)">([^<]+)</a>',
                    html)[:int(args.get("max_results", 5))]
                return True, json.dumps([{"url": u, "title": t} for u, t in results], indent=2)
            except Exception as e: return False, str(e)
        if name == "web_fetch":
            try:
                from urllib.request import Request, urlopen
                req = Request(args["url"], headers={"User-Agent": "Mozilla/5.0"})
                html = urlopen(req, timeout=20).read().decode("utf-8", errors="replace")
                text = re.sub(r"<script.*?</script>", "", html, flags=re.S)
                text = re.sub(r"<style.*?</style>", "", text, flags=re.S)
                text = re.sub(r"<[^>]+>", "", text)
                text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
                mc = int(args.get("max_chars", 8000))
                return True, text[:mc] + ("…" if len(text) > mc else "")
            except Exception as e: return False, str(e)
        if name == "http_request":
            if not REQUESTS_OK: return False, "requests library not available"
            try:
                method = args["method"].upper(); url = args["url"]; s = _session()
                if method == "GET": r = s.get(url, headers=args.get("headers"), timeout=30)
                elif method == "POST": r = s.post(url, headers=args.get("headers"),
                                                   json=args.get("json"), timeout=30)
                else: return False, f"unsupported method: {method}"
                return True, f"status {r.status_code}\n{r.text[:4000]}"
            except Exception as e: return False, str(e)
        if name == "open_url": return d.open_url(args["url"])
        if name == "schedule_add":
            try:
                run_at = args["run_at"]
                m = re.match(r"in\s+(\d+)\s*([mh])", str(run_at).lower())
                if m:
                    n, unit = int(m.group(1)), m.group(2)
                    dt = datetime.now() + (timedelta(minutes=n) if unit == "m" else timedelta(hours=n))
                    run_at = dt.isoformat(timespec="seconds")
                else:
                    try:
                        dt = datetime.strptime(run_at.replace("T", " ")[:16], "%Y-%m-%d %H:%M")
                        run_at = dt.isoformat(timespec="seconds")
                    except Exception: pass
                s = self.schedules.add(agent=args["agent"], input_=args["input"],
                                        run_at=run_at, repeat=args.get("repeat", "none"))
                return True, f"scheduled: {s['id']} for {run_at}"
            except Exception as e: return False, str(e)
        if name == "schedule_list": return True, json.dumps(self.schedules.all(), indent=2)
        if name == "schedule_remove":
            self.schedules.remove(args["id"]); return True, f"removed {args['id']}"
        if name == "write_plugin":
            try:
                pname = args["name"]
                if not pname.endswith(".py"): pname += ".py"
                safe = safe_filename(pname)
                path = os.path.join(PLUGINS_DIR, safe)
                os.makedirs(PLUGINS_DIR, exist_ok=True)
                with open(path, "w", encoding="utf-8") as f: f.write(args["content"])
                self.plugins.load_all()
                return True, f"plugin '{safe}' written and loaded ({len(self.plugins.by_name)} total)"
            except Exception as e: return False, str(e)
        if name == "reload_plugins":
            self.plugins.load_all()
            return True, f"reloaded {len(self.plugins.by_name)}: " + ", ".join(sorted(self.plugins.by_name))
        if name == "wait":
            secs = float(args.get("seconds", 1)); end = time.time() + secs
            while time.time() < end:
                if cancel and cancel.is_cancelled(): raise TaskCancelled()
                time.sleep(min(0.15, max(0.0, end - time.time())))
            return True, f"waited {secs}s"
        if name == "list_attachments":
            atts = self.attachments.list()
            if not atts: return True, "(no attachments)"
            return True, json.dumps([{"id": a["id"], "name": a["name"],
                                        "size": a["size"], "mime": a["mime"],
                                        "ts": a["ts"]} for a in atts], indent=2)
        if name == "read_attachment":
            return self.attachments.read_text(args["id"], int(args.get("max_chars", 8000)))
        if name == "view_attachment":
            vision_ok = ctx.get("model") in PROVIDERS.get(ctx.get("provider", ""), {}).get("vision_models", [])
            if not vision_ok:
                return False, f"Model '{ctx.get('model')}' doesn't support vision."
            ok, data, mime = self.attachments.read_bytes(args["id"])
            if not ok: return False, f"attachment '{args['id']}' not found"
            try:
                b64, mime2 = _encode_image(data, int(args.get("max_width", 1024)))
                return True, {"_vision": {"b64": b64, "mime": mime2,
                                          "summary": f"Attachment: {args['id']}"}}
            except Exception as e: return False, str(e)
        if name == "spawn_subagent":
            return self._spawn_subagent(args["role"], args["task"], int(args.get("timeout", 300)), ctx)
        if name == "spawn_subagent_batch":
            return self._spawn_subagents_batch(args["tasks"], int(args.get("timeout", 600)), ctx)
        if name == "create_chart":
            return True, {"_visual": {"id": uuid.uuid4().hex[:8], "type": "chart",
                                       "chart_type": args.get("chart_type", "bar"),
                                       "title": args.get("title", ""),
                                       "data": args.get("data", {}),
                                       "options": args.get("options", {})}}
        if name == "create_diagram":
            return True, {"_visual": {"id": uuid.uuid4().hex[:8], "type": "diagram",
                                       "title": args.get("title", ""),
                                       "content": args.get("content", "")}}
        if name == "create_html_view":
            return True, {"_visual": {"id": uuid.uuid4().hex[:8], "type": "html",
                                       "title": args.get("title", ""),
                                       "content": args.get("html", "")}}
        if name == "open_app_connector":
            app_id = args["app_id"]
            if app_id not in APP_CONNECTORS:
                return False, f"unknown app: {app_id}. Available: {list(APP_CONNECTORS)}"
            app = APP_CONNECTORS[app_id]
            return True, {"_visual": {"id": uuid.uuid4().hex[:8], "type": "html",
                                       "title": app["title"], "content": app["html"]}}
        if name == "list_app_connectors":
            return True, json.dumps([{"app_id": k, "title": v["title"]}
                                      for k, v in APP_CONNECTORS.items()], indent=2)
        if name == "recall_similar_tasks":
            similar = self.learnings.find_similar(self._last_agent_name, args["query"])
            if not similar: return True, "(no similar tasks found)"
            return True, json.dumps([{"input": s.get("input"),
                                        "tools": [t.get("name") for t in s.get("tools", [])[:10]],
                                        "summary": s.get("summary", "")[:300],
                                        "use_count": s.get("use_count", 1)}
                                       for s in similar], indent=2)
        return False, f"unknown tool: {name}"

    def _spawn_subagent(self, role, task, timeout, ctx):
        sub_id = uuid.uuid4().hex[:8]
        result = {"out": None, "done": threading.Event()}
        self.bus.publish({"type": "subagent_start", "id": sub_id, "role": role, "task": task[:200]})
        self._ui("phase", f"Spawning subagent [{role}] for: {task[:80]}")
        def run():
            try:
                out, _ = self._run_subagent_loop(role, task, ctx)
                result["out"] = out
            except Exception as e: result["out"] = f"error: {e}"
            finally:
                result["done"].set()
                self.bus.publish({"type": "subagent_end", "id": sub_id, "role": role})
        threading.Thread(target=run, daemon=True).start()
        result["done"].wait(timeout=timeout)
        if not result["done"].is_set(): return False, f"subagent [{role}] timed out"
        out = result["out"] or "(no output)"
        self.bus.publish({"type": "subagent_output", "id": sub_id, "role": role, "output": out[:500]})
        return True, f"[{role}]\n{out}"

    def _spawn_subagents_batch(self, tasks, timeout, ctx):
        if not isinstance(tasks, list) or not tasks: return False, "tasks must be non-empty list"
        max_subs = int(self.settings.get("max_subagents", 5))
        if len(tasks) > max_subs: return False, f"too many subagents ({len(tasks)} > {max_subs})"
        slots = []
        for i, t in enumerate(tasks):
            role = t.get("role", f"helper_{i}"); task_text = t.get("task", "")
            if not task_text: continue
            sub_id = uuid.uuid4().hex[:8]
            slot = {"id": sub_id, "role": role, "task": task_text,
                    "out": None, "done": threading.Event()}
            slots.append(slot)
            self.bus.publish({"type": "subagent_start", "id": sub_id, "role": role, "task": task_text[:200]})
        if not slots: return False, "no valid tasks"
        def run_slot(slot):
            try:
                out, _ = self._run_subagent_loop(slot["role"], slot["task"], ctx)
                slot["out"] = out
            except Exception as e: slot["out"] = f"error: {e}"
            finally:
                slot["done"].set()
                self.bus.publish({"type": "subagent_end", "id": slot["id"], "role": slot["role"]})
        threads = [threading.Thread(target=run_slot, args=(s,), daemon=True) for s in slots]
        for th in threads: th.start()
        deadline = time.time() + timeout
        for s in slots:
            remaining = max(0, deadline - time.time())
            s["done"].wait(timeout=remaining)
        out_lines = []
        for s in slots:
            status = "done" if s["done"].is_set() else "timed out"
            out_lines.append(f"=== [{s['role']}] ({status}) ===")
            out_lines.append(s["out"] or "(no output)")
            self.bus.publish({"type": "subagent_output", "id": s["id"],
                              "role": s["role"], "output": (s["out"] or "")[:500]})
        return True, "\n".join(out_lines)

    def _run_subagent_loop(self, role, task, ctx):
        provider = ctx.get("provider", "openai"); model = ctx.get("model", "gpt-4o-mini")
        key = self.resolve_key(provider)
        if not key: return "error: no API key", False
        adapter = PROVIDERS.get(provider, {}).get("adapter", "openai")
        vision_ok = model in PROVIDERS.get(provider, {}).get("vision_models", [])
        sub_tools = [t for t in ANDROID_TOOLS if t["name"] not in
                     ("spawn_subagent", "spawn_subagent_batch", "ask_user", "task_complete")]
        sub_tools += self.plugins.schemas()
        if not vision_ok:
            sub_tools = [t for t in sub_tools if t["name"] not in
                         ("see_screen", "view_image", "view_attachment")]
        sub_system = (f"You are a subagent with role: {role}\n"
                      f"Your task: {task}\n\n"
                      f"You are a helper agent spawned by a parent ARIA agent. "
                      f"Complete your task efficiently. When done, respond with a "
                      f"clear summary. Do NOT spawn more subagents. Do NOT call task_complete.")
        messages = [{"role": "system", "content": sub_system},
                    {"role": "user", "content": task}]
        sub_id = f"loop_{uuid.uuid4().hex[:8]}"
        with self._subagent_lock:
            self._subagents[sub_id] = {"role": role, "task": task,
                                        "started": time.time(), "status": "running"}
        try:
            for _ in range(15):
                try: resp = call_llm(provider, key, model, sub_system, messages, sub_tools)
                except LLMError as e:
                    with self._subagent_lock: self._subagents[sub_id]["status"] = "error"
                    return f"error: {e}", False
                if resp["type"] == "text":
                    with self._subagent_lock: self._subagents[sub_id]["status"] = "done"
                    return resp.get("text") or "done", True
                if adapter == "openai":
                    messages.append({"role": "assistant", "content": resp.get("text") or "",
                                      "tool_calls": [{"id": c["id"], "type": "function",
                                                      "function": {"name": c["name"],
                                                                   "arguments": json.dumps(c["args"])}}
                                                     for c in resp["calls"]]})
                elif adapter == "anthropic":
                    blocks = []
                    if resp.get("text"): blocks.append({"type": "text", "text": resp["text"]})
                    for c in resp["calls"]:
                        blocks.append({"type": "tool_use", "id": c["id"],
                                        "name": c["name"], "input": c["args"]})
                    messages.append({"role": "assistant", "content": blocks})
                elif adapter == "gemini":
                    parts = []
                    if resp.get("text"): parts.append({"text": resp["text"]})
                    for c in resp["calls"]:
                        parts.append({"functionCall": {"name": c["name"], "args": c["args"]}})
                    messages.append({"role": "model", "parts": parts})
                for call in resp["calls"]:
                    ok, out = self._subagent_exec_tool(call, ctx)
                    if ok and isinstance(out, dict) and "_vision" in out:
                        self._append_tool_result(messages, adapter, call, out)
                    else:
                        self._append_tool_result(messages, adapter, call, out if ok else f"ERROR: {out}")
            with self._subagent_lock: self._subagents[sub_id]["status"] = "max_rounds"
            return "reached max rounds without answer", False
        finally: pass

    def _subagent_exec_tool(self, call, ctx):
        name = call["name"]; args = call.get("args") or {}
        if name in ("spawn_subagent", "spawn_subagent_batch", "write_plugin",
                    "reload_plugins", "schedule_add", "schedule_remove"):
            return False, f"'{name}' not allowed in subagent context"
        if name in self.plugins.by_name: ok, out = self.plugins.call(name, args)
        else: ok, out = self._core_tool(name, args, None, ctx)
        return ok, out

    @staticmethod
    def _append_tool_result(messages, adapter, call, result):
        if isinstance(result, dict) and "_vision" in result:
            v = result["_vision"]; b64 = v.get("b64", ""); mime = v.get("mime", "image/png")
            summary = v.get("summary", "image")
            if adapter == "anthropic":
                messages.append({"role": "user", "content": [{
                    "type": "tool_result", "tool_use_id": call["id"],
                    "content": [{"type": "text", "text": summary},
                                {"type": "image", "source": {"type": "base64",
                                                              "media_type": mime, "data": b64}}]}]})
                return
            if adapter == "gemini":
                messages.append({"role": "user", "parts": [
                    {"functionResponse": {"name": call["name"],
                                          "response": {"result": summary}}},
                    {"inlineData": {"mimeType": mime, "data": b64}}]})
                return
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": summary})
            messages.append({"role": "user", "content": [
                {"type": "text", "text": "Image attached:"},
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}]})
            return
        if adapter == "openai":
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": str(result)[:8000]})
        elif adapter == "anthropic":
            messages.append({"role": "user", "content": [{
                "type": "tool_result", "tool_use_id": call["id"], "content": str(result)[:8000]}]})
        elif adapter == "gemini":
            messages.append({"role": "user", "parts": [{
                "functionResponse": {"name": call["name"],
                                     "response": {"result": str(result)[:8000]}}}]})

class CancelToken:
    def __init__(self): self._ev = threading.Event()
    def cancel(self): self._ev.set()
    def is_cancelled(self): return self._ev.is_set()

class TaskCancelled(Exception): pass

class AuditLog:
    _lock = threading.Lock()
    @classmethod
    def write(cls, action, args, ok, note=""):
        try:
            with cls._lock:
                line = json.dumps({"ts": datetime.now().isoformat(timespec="seconds"),
                                    "action": action,
                                    "args": redact(json.dumps(args, default=str))[:1500],
                                    "ok": bool(ok), "note": redact(note)[:300]})
                os.makedirs(os.path.dirname(AUDIT_FILE), exist_ok=True)
                with open(AUDIT_FILE, "a", encoding="utf-8") as f: f.write(line + "\n")
        except Exception: pass

def _short_args(args):
    try:
        s = json.dumps(args, default=str)
        return s if len(s) < 70 else s[:67] + "…"
    except Exception: return str(args)[:70]

def _encode_image(data, max_width=1024):
    if not data: raise ValueError("empty image")
    if PIL_OK:
        import io
        img = _PILImage.open(io.BytesIO(data))
        if img.mode not in ("RGB", "L"): img = img.convert("RGB")
        if img.width > max_width:
            ratio = max_width / img.width
            img = img.resize((max_width, max(1, int(img.height * ratio))), _PILImage.LANCZOS)
        buf = io.BytesIO(); img.save(buf, format="PNG", optimize=True)
        png = buf.getvalue()
        if len(png) <= 1_000_000: return base64.b64encode(png).decode("ascii"), "image/png"
        buf = io.BytesIO(); img.save(buf, format="JPEG", quality=85, optimize=True)
        return base64.b64encode(buf.getvalue()).decode("ascii"), "image/jpeg"
    if len(data) > 1_500_000: raise ValueError("image too large and Pillow not installed")
    return base64.b64encode(data).decode("ascii"), "image/png"

# ============================================================================
# SCHEDULES + SCHEDULER
# ============================================================================
class ScheduleStore:
    def __init__(self):
        self.items = []; self.lock = threading.Lock(); self._load()
    def _load(self):
        if os.path.exists(SCHEDULES_FILE):
            try:
                data = json.load(open(SCHEDULES_FILE, encoding="utf-8"))
                if isinstance(data, list): self.items = data
            except Exception: self.items = []
    def save(self):
        try: atomic_write_json(SCHEDULES_FILE, self.items)
        except Exception as e: logging.warning(f"schedule save: {e}")
    def add(self, agent, input_, run_at, repeat="none"):
        s = {"id": uuid.uuid4().hex[:8], "agent": agent, "input": input_,
             "run_at": run_at, "repeat": repeat, "enabled": True,
             "status": "pending", "last_run": None, "last_output": "",
             "created": datetime.now().isoformat(timespec="seconds")}
        with self.lock: self.items.append(s); self.save()
        return dict(s)
    def update(self, sid, **kw):
        with self.lock:
            for s in self.items:
                if s["id"] == sid: s.update(kw); break
            self.save()
    def remove(self, sid):
        with self.lock: self.items = [s for s in self.items if s["id"] != sid]; self.save()
    def get(self, sid):
        with self.lock:
            for s in self.items:
                if s["id"] == sid: return dict(s)
        return None
    def all(self):
        with self.lock: return [dict(s) for s in self.items]
    def due(self):
        now = datetime.now(); out = []
        with self.lock:
            for s in self.items:
                if not s.get("enabled", True): continue
                if s.get("status") == "running": continue
                try: when = datetime.fromisoformat(s["run_at"])
                except Exception: continue
                if when <= now: out.append(dict(s))
        return out
    def mark_running(self, sid):
        self.update(sid, status="running",
                    last_run=datetime.now().isoformat(timespec="seconds"))
    def mark_done(self, sid, output):
        with self.lock:
            for s in self.items:
                if s["id"] != sid: continue
                s["last_output"] = (output or "")[:2000]
                repeat = s.get("repeat", "none")
                if repeat and repeat != "none":
                    s["status"] = "pending"
                    try:
                        when = datetime.fromisoformat(s["run_at"])
                        delta = {"hourly": timedelta(hours=1), "daily": timedelta(days=1),
                                  "weekly": timedelta(weeks=1)}.get(repeat)
                        if delta: s["run_at"] = (when + delta).isoformat(timespec="seconds")
                    except Exception: pass
                else: s["status"] = "done"
                break
            self.save()

class Scheduler:
    def __init__(self, store, agent, bus, tick=30):
        self.store = store; self.agent = agent; self.bus = bus
        self.tick = tick; self._stop = threading.Event(); self._thread = None
    def start(self):
        if self._thread and self._thread.is_alive(): return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
    def stop(self): self._stop.set()
    def _loop(self):
        while not self._stop.is_set():
            try: self._check()
            except Exception as e: logging.warning(f"scheduler: {e}")
            self._stop.wait(self.tick)
    def _check(self):
        for sched in self.store.due(): self._fire(sched)
    def _fire(self, sched):
        sid = sched["id"]; self.store.mark_running(sid)
        def cb(out):
            self.store.mark_done(sid, out)
            self.bus.publish({"type": "schedule_fired", "schedule_id": sid,
                              "agent": sched.get("agent"), "output": (out or "")[:200]})
        try: self.agent.run_agent(sched["agent"], sched["input"], cb)
        except Exception as e:
            logging.warning(f"schedule fire: {e}")
            self.store.mark_done(sid, f"error: {e}")

# ============================================================================
# WEB UI
# ============================================================================
WEB_HTML = r'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover,user-scalable=no">
<meta name="theme-color" content="#0f172a">
<title>ARIA — Android Agent</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/mermaid@10/dist/mermaid.min.js"></script>
<style>
:root {
  --bg:#0f172a; --panel:#1e293b; --panel2:#334155; --border:#475569;
  --text:#e2e8f0; --dim:#94a3b8; --primary:#6366f1; --accent:#8b5cf6;
  --success:#10b981; --warning:#f59e0b; --danger:#ef4444; --info:#06b6d4;
  --mono:'SF Mono','Menlo','Consolas',monospace;
}
* { box-sizing:border-box; -webkit-tap-highlight-color:transparent; }
html,body { margin:0; padding:0; height:100%; background:var(--bg); color:var(--text);
  font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;
  font-size:14px; overflow:hidden; }
body { display:flex; flex-direction:column; }
#header { display:flex; align-items:center; gap:8px; padding:10px 14px;
  background:var(--panel); border-bottom:1px solid var(--border); flex-shrink:0; }
#brand { display:flex; align-items:baseline; gap:6px; }
#brand h1 { margin:0; font-size:17px; font-weight:700;
  background:linear-gradient(135deg,var(--primary),var(--accent));
  -webkit-background-clip:text; -webkit-text-fill-color:transparent; }
#brand small { font-size:10px; color:var(--dim); }
#actions { display:flex; gap:4px; margin-left:auto; }
#actions button { background:transparent; border:1px solid var(--border);
  color:var(--text); width:34px; height:34px; border-radius:6px; font-size:15px; cursor:pointer; }
#actions button:hover { background:var(--panel2); }
#device-bar { display:flex; align-items:center; gap:8px; padding:6px 14px;
  background:var(--panel); border-bottom:1px solid var(--border);
  font-size:11px; color:var(--dim); flex-shrink:0; }
#mode-badge { padding:2px 8px; border-radius:4px; font-weight:600; font-size:10px;
  letter-spacing:0.5px; text-transform:uppercase; }
#mode-badge.root { background:#064e3b; color:#6ee7b7; }
#mode-badge.adb { background:#1e3a8a; color:#93c5fd; }
#mode-badge.none { background:#7f1d1d; color:#fca5a5; }
#device-info { flex:1; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
#session-bar { display:flex; gap:4px; padding:6px 14px; background:var(--panel);
  border-bottom:1px solid var(--border); flex-shrink:0; overflow-x:auto; align-items:center; }
#session-bar select { background:var(--panel2); color:var(--text);
  border:1px solid var(--border); border-radius:4px; padding:4px 8px;
  font-size:12px; flex:1; max-width:240px; min-width:120px; }
#session-bar button { background:var(--panel2); color:var(--text);
  border:1px solid var(--border); border-radius:4px; padding:4px 10px;
  font-size:11px; cursor:pointer; white-space:nowrap; }
#chat { flex:1; overflow-y:auto; padding:16px 14px; display:flex;
  flex-direction:column; gap:8px; -webkit-overflow-scrolling:touch; }
.msg { max-width:85%; word-wrap:break-word; white-space:pre-wrap;
  line-height:1.5; font-size:14px; animation:slideIn 0.15s ease-out; }
@keyframes slideIn { from { opacity:0; transform:translateY(4px); } to { opacity:1; transform:translateY(0); } }
.msg.user { align-self:flex-end; background:linear-gradient(135deg,#4f46e5,#7c3aed);
  padding:10px 14px; border-radius:16px 16px 4px 16px; color:white; }
.msg.agent { align-self:flex-start; background:var(--panel);
  padding:10px 14px; border-radius:16px 16px 16px 4px; }
.msg.tool { align-self:flex-start; font-family:var(--mono); font-size:11px;
  color:var(--dim); padding:3px 10px; margin-left:12px;
  border-left:2px solid var(--border); max-width:90%; }
.msg.tool.ok { color:var(--success); border-left-color:var(--success); }
.msg.tool.fail { color:var(--danger); border-left-color:var(--danger); }
.msg.phase { align-self:center; font-size:11px; color:var(--dim);
  font-style:italic; padding:2px 10px; }
.msg.error { align-self:stretch; color:var(--danger); background:#3f1d1d;
  padding:10px 14px; border-radius:8px; border:1px solid var(--danger); font-size:12px; }
.msg.subagent { align-self:stretch; font-size:12px; padding:8px 12px;
  border-left:3px solid var(--info); background:var(--panel); border-radius:6px; }
.msg.subagent .role { font-weight:700; color:var(--info); }
.msg.visual { align-self:stretch; padding:10px; background:var(--panel);
  border-radius:10px; border:1px solid var(--border); max-width:100%; }
.msg.visual h4 { margin:0 0 8px; font-size:12px; color:var(--dim);
  font-weight:600; text-transform:uppercase; letter-spacing:0.5px; }
.msg.visual canvas { max-width:100%; height:auto; }
.msg.visual iframe { width:100%; border:1px solid var(--border); border-radius:6px; }
.msg.visual .mermaid { background:#fff; padding:10px; border-radius:6px; }
#input-area { background:var(--panel); border-top:1px solid var(--border);
  padding:10px 14px; flex-shrink:0; padding-bottom:calc(10px + env(safe-area-inset-bottom)); }
#input-top { display:flex; gap:6px; margin-bottom:8px; align-items:center; }
#agent-select { flex:1; background:var(--panel2); color:var(--text);
  border:1px solid var(--border); border-radius:6px; padding:6px 10px; font-size:13px; }
#long-term-label { display:flex; align-items:center; gap:4px;
  font-size:11px; color:var(--dim); white-space:nowrap; }
#attachment-chips { display:flex; gap:4px; flex-wrap:wrap; margin-bottom:6px; }
.att-chip { background:var(--panel2); padding:3px 8px; border-radius:12px;
  font-size:11px; display:flex; align-items:center; gap:4px; max-width:200px; }
.att-chip button { background:none; border:none; color:var(--danger);
  cursor:pointer; font-size:14px; padding:0 2px; }
.att-chip span { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
#input-bottom { display:flex; gap:8px; align-items:flex-end; }
#attach-btn { background:var(--panel2); border:1px solid var(--border);
  color:var(--text); width:44px; height:44px; border-radius:10px; font-size:18px; cursor:pointer; }
#input { flex:1; background:var(--panel2); color:var(--text);
  border:1px solid var(--border); border-radius:10px; padding:10px 12px;
  font-family:inherit; font-size:14px; resize:none; min-height:44px; max-height:180px; line-height:1.4; }
#input:focus { outline:none; border-color:var(--primary); }
#send { background:linear-gradient(135deg,var(--primary),var(--accent));
  color:white; border:none; padding:0 18px; height:44px;
  border-radius:10px; font-size:14px; font-weight:600; cursor:pointer; white-space:nowrap; }
#send:disabled { opacity:0.4; cursor:not-allowed; }
#stop { display:none; background:var(--danger); color:white; border:none;
  width:44px; height:44px; border-radius:10px; font-size:18px; cursor:pointer; }
#continue-bar { display:none; padding:6px 14px; background:var(--panel);
  border-top:1px solid var(--border); flex-shrink:0; }
#continue-bar.show { display:block; }
#continue-btn { width:100%; padding:10px; background:linear-gradient(135deg,#059669,#10b981);
  color:white; border:none; border-radius:8px; font-size:13px; font-weight:600; cursor:pointer; }
.modal-bg { position:fixed; inset:0; background:rgba(0,0,0,0.75);
  display:flex; align-items:center; justify-content:center; z-index:1000; padding:16px; }
.modal { background:var(--panel); border:1px solid var(--border);
  border-radius:12px; padding:20px; max-width:520px; width:100%;
  max-height:85vh; overflow-y:auto; box-shadow:0 20px 60px rgba(0,0,0,0.5); }
.modal h3 { margin:0 0 14px; font-size:17px; }
.modal p { margin:0 0 16px; font-size:14px; line-height:1.5;
  white-space:pre-wrap; word-break:break-word; color:var(--dim); }
.modal-buttons { display:flex; gap:8px; justify-content:flex-end; flex-wrap:wrap; margin-top:16px; }
.modal-buttons button { padding:10px 18px; border-radius:8px; border:none;
  font-size:13px; font-weight:600; cursor:pointer; }
.btn-primary { background:linear-gradient(135deg,var(--primary),var(--accent)); color:white; }
.btn-secondary { background:var(--panel2); color:var(--text); border:1px solid var(--border); }
.btn-danger { background:var(--danger); color:white; }
.btn-sm { padding:4px 10px !important; font-size:11px !important; }
.modal input[type=text], .modal input[type=password], .modal textarea, .modal select {
  width:100%; background:var(--panel2); color:var(--text);
  border:1px solid var(--border); border-radius:8px; padding:10px 12px;
  font-family:inherit; font-size:13px; margin-bottom:12px; }
.modal textarea { min-height:120px; resize:vertical; font-family:var(--mono); font-size:12px; }
.modal label { display:block; font-size:12px; color:var(--dim); margin-bottom:6px; font-weight:500; }
.modal label.check { display:flex; align-items:center; gap:8px;
  color:var(--text); font-size:13px; margin-bottom:10px; cursor:pointer; }
.modal input[type=checkbox] { width:16px; height:16px; }
.modal h4 { margin:16px 0 10px; font-size:12px; color:var(--primary);
  text-transform:uppercase; letter-spacing:1px; font-weight:600; }
.modal table { width:100%; font-size:12px; border-collapse:collapse; }
.modal table th { text-align:left; padding:8px 6px;
  border-bottom:1px solid var(--border); color:var(--dim);
  font-weight:600; font-size:11px; text-transform:uppercase; }
.modal table td { padding:8px 6px; border-bottom:1px solid var(--panel2); }
.plugin-actions { display:flex; gap:4px; }
.plugin-list { list-style:none; padding:0; margin:8px 0; }
.plugin-list li { display:flex; align-items:center; gap:8px;
  padding:6px 8px; background:var(--panel2); margin-bottom:4px; border-radius:6px;
  font-family:var(--mono); font-size:12px; }
.plugin-list li .name { flex:1; overflow:hidden; text-overflow:ellipsis; }
.tab-bar { display:flex; gap:4px; margin-bottom:12px;
  border-bottom:1px solid var(--border); padding-bottom:8px; }
.tab-bar button { background:transparent; border:1px solid var(--border);
  color:var(--dim); padding:6px 12px; border-radius:6px; font-size:12px; cursor:pointer; }
.tab-bar button.active { background:var(--primary); color:white; border-color:var(--primary); }
#toast { position:fixed; bottom:80px; left:50%; transform:translateX(-50%);
  background:var(--panel2); color:var(--text); padding:10px 20px;
  border-radius:20px; font-size:12px; opacity:0; transition:opacity 0.3s;
  z-index:2000; pointer-events:none; border:1px solid var(--border); }
#toast.show { opacity:1; }
@media (max-width: 600px) {
  #brand small { display:none; }
  .msg { max-width:95%; }
  .modal { padding:16px; }
}
</style>
</head>
<body>
<div id="header">
  <div id="brand"><h1>ARIA</h1><small>ANDROID AGENT</small></div>
  <div id="actions">
    <button onclick="openSettings()" title="Settings">⚙</button>
    <button onclick="openPlugins()" title="Plugins">🧩</button>
    <button onclick="openSchedules()" title="Schedules">📅</button>
    <button onclick="openLearnings()" title="Learned approaches">🧠</button>
  </div>
</div>
<div id="device-bar">
  <span id="mode-badge">…</span>
  <span id="device-info">connecting…</span>
</div>
<div id="session-bar">
  <select id="session-select" onchange="switchSession(this.value)"></select>
  <button onclick="newSession()">+ New</button>
  <button onclick="renameSession()">Rename</button>
  <button onclick="deleteSession()">✕</button>
</div>
<div id="chat"></div>
<div id="continue-bar">
  <button id="continue-btn" onclick="continueRun()">▶ Continue from where you left off</button>
</div>
<div id="input-area">
  <div id="attachment-chips"></div>
  <div id="input-top">
    <select id="agent-select"></select>
    <label id="long-term-label"><input type="checkbox" id="long-term-cb"> Long-term</label>
  </div>
  <div id="input-bottom">
    <button id="attach-btn" onclick="document.getElementById('file-input').click()" title="Attach file">📎</button>
    <input type="file" id="file-input" style="display:none" multiple onchange="handleFiles(this.files)">
    <textarea id="input" placeholder="Ask ARIA to do something…" rows="1"></textarea>
    <button id="stop" onclick="stopRun()">■</button>
    <button id="send" onclick="sendMessage()">Send</button>
  </div>
</div>
<div id="modals"></div>
<div id="toast"></div>

<script>
let lastId = 0, isRunning = false, sessions = [], pendingAttachments = [], lastIncomplete = false;
let cachedProviders = {};
const chartInstances = {};

function $(id) { return document.getElementById(id); }
function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g,
  c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
async function api(path, opts) {
  try { const r = await fetch(path, opts); return await r.json(); }
  catch (e) { return {error: String(e)}; }
}
function toast(msg) {
  const t = $('toast'); t.textContent = msg; t.classList.add('show');
  setTimeout(() => t.classList.remove('show'), 2000);
}
function addMsg(role, text, extra) {
  const c = $('chat');
  const d = document.createElement('div');
  d.className = 'msg ' + role + (extra ? ' ' + extra : '');
  d.textContent = text;
  c.appendChild(d); c.scrollTop = c.scrollHeight;
  return d;
}
function clearChat() { $('chat').innerHTML = ''; }

function addVisual(viz) {
  const c = $('chat');
  const div = document.createElement('div');
  div.className = 'msg visual';
  const title = viz.title ? `<h4>${esc(viz.title)}</h4>` : '';
  div.innerHTML = title;
  if (viz.type === 'chart') {
    const canvas = document.createElement('canvas');
    canvas.id = 'chart-' + viz.id;
    div.appendChild(canvas);
    c.appendChild(div); c.scrollTop = c.scrollHeight;
    if (typeof Chart !== 'undefined') {
      try {
        const cfg = { type: viz.chart_type || 'bar', data: viz.data || {},
          options: Object.assign({responsive: true, maintainAspectRatio: true}, viz.options || {})};
        chartInstances[viz.id] = new Chart(canvas, cfg);
      } catch (e) {
        div.innerHTML += `<p style="color:var(--danger)">Chart error: ${esc(e.message)}</p>`;
      }
    } else {
      div.innerHTML += '<p style="color:var(--dim)">Chart.js not loaded</p>';
    }
  } else if (viz.type === 'diagram') {
    const mdiv = document.createElement('div');
    mdiv.className = 'mermaid';
    mdiv.textContent = viz.content || '';
    div.appendChild(mdiv);
    c.appendChild(div); c.scrollTop = c.scrollHeight;
    if (typeof mermaid !== 'undefined') {
      try { mermaid.run({nodes: [mdiv]}); } catch (e) {}
    }
  } else if (viz.type === 'html') {
    const iframe = document.createElement('iframe');
    iframe.sandbox = 'allow-scripts';
    iframe.srcdoc = viz.content || '';
    iframe.style.cssText = 'width:100%;height:420px;border:1px solid #475569;border-radius:6px;background:#1e293b';
    div.appendChild(iframe);
    c.appendChild(div); c.scrollTop = c.scrollHeight;
  }
}

async function handleFiles(files) {
  for (const f of files) {
    const reader = new FileReader();
    reader.onload = async () => {
      const b64 = reader.result.split(',')[1];
      const res = await api('/api/upload', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({name: f.name, type: f.type, data: b64}),
      });
      if (res.id) {
        pendingAttachments.push(res);
        renderAttachments();
        await api('/api/session/attach', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({id: res.id}),
        });
      } else { toast('Upload failed: ' + (res.error || 'unknown')); }
    };
    reader.readAsDataURL(f);
  }
}

function renderAttachments() {
  const c = $('attachment-chips');
  c.innerHTML = '';
  pendingAttachments.forEach((att, i) => {
    const chip = document.createElement('div');
    chip.className = 'att-chip';
    chip.innerHTML = `<span>📎 ${esc(att.name)}</span><button onclick="removeAttachment(${i})">×</button>`;
    c.appendChild(chip);
  });
}
function removeAttachment(idx) { pendingAttachments.splice(idx, 1); renderAttachments(); }

async function poll() {
  try {
    const r = await api(`/api/poll?since=${lastId}&timeout=25`);
    try {
      if (r.events) for (const ev of r.events) handleEvent(ev);
    } finally {
      if (r.next_id) lastId = r.next_id;
    }
  } catch (e) {}
  setTimeout(poll, 100);
}

function handleEvent(ev) {
  if (ev.type === 'agent_event') {
    const k = ev.kind, p = ev.payload;
    if (k === 'phase') addMsg('phase', p);
    else if (k === 'step') {
      const [i, total, desc, state] = p;
      const mark = {running:'▸', ok:'✓', fail:'✕'}[state] || '·';
      addMsg('tool', `[${i}/${total}] ${mark} ${desc}`,
              state === 'ok' ? 'ok' : (state === 'fail' ? 'fail' : ''));
    } else if (k === 'stream') addMsg('agent', String(p));
  } else if (ev.type === 'confirm_request') showConfirm(ev);
  else if (ev.type === 'run_start') {
    isRunning = true; $('send').disabled = true; $('stop').style.display = 'block';
    $('continue-bar').classList.remove('show');
  } else if (ev.type === 'run_end') {
    isRunning = false; $('send').disabled = false; $('stop').style.display = 'none';
    lastIncomplete = !!ev.incomplete;
    if (lastIncomplete) $('continue-bar').classList.add('show');
    refreshSessions();
  } else if (ev.type === 'schedule_fired') {
    addMsg('phase', `📅 Schedule fired: ${ev.agent}`);
  } else if (ev.type === 'visual') {
    addVisual(ev.data);
  } else if (ev.type === 'subagent_start') {
    const d = addMsg('subagent', '');
    d.innerHTML = `<div class="role">🔹 Subagent [${esc(ev.role)}]</div><div>${esc(ev.task)}</div>`;
  } else if (ev.type === 'subagent_end') {
  } else if (ev.type === 'subagent_output') {
    const d = addMsg('subagent', '');
    d.innerHTML = `<div class="role">✔ Subagent [${esc(ev.role)}] done</div><div style="font-size:11px;margin-top:4px;color:var(--dim)">${esc(ev.output)}</div>`;
  } else if (ev.type === 'final_output') {
    const chat = $('chat');
    const lastMsg = chat.lastElementChild;
    const lastIsAgent = lastMsg && lastMsg.classList.contains('agent');
    const lastText = lastIsAgent ? (lastMsg.textContent || '').trim() : '';
    const finalText = (ev.text || '').trim();
    if (finalText && finalText !== lastText) {
      addMsg('agent', ev.text);
    }
  }
}

function showConfirm(ev) {
  const modal = document.createElement('div'); modal.className = 'modal-bg';
  let body = `<h3>${esc(ev.title)}</h3><p>${esc(ev.message)}</p>`;
  let btns = '';
  if (ev.kind === 'yesno') {
    btns = `<button class="btn-danger" onclick="answer('${ev.req_id}', false)">Cancel</button>
            <button class="btn-primary" onclick="answer('${ev.req_id}', true)">Confirm</button>`;
  } else if (ev.kind === 'input') {
    body += `<input type="text" id="ci-${ev.req_id}" value="${esc(ev.default || '')}" placeholder="Your answer…">`;
    btns = `<button class="btn-secondary" onclick="answer('${ev.req_id}', '')">Skip</button>
            <button class="btn-primary" onclick="answerInput('${ev.req_id}')">Send</button>`;
  } else if (ev.kind === 'choice') {
    btns = ev.options.map((o, i) =>
      `<button class="${i === 0 ? 'btn-primary' : 'btn-secondary'}" onclick='answer(${JSON.stringify(ev.req_id)}, ${JSON.stringify(o)})'>${esc(o)}</button>`
    ).join('');
  }
  modal.innerHTML = `<div class="modal">${body}<div class="modal-buttons">${btns}</div></div>`;
  $('modals').appendChild(modal);
  const inp = modal.querySelector('input[type=text]');
  if (inp) setTimeout(() => inp.focus(), 100);
}
async function answer(reqId, value) {
  await api('/api/confirm', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({req_id: reqId, value})});
  $('modals').innerHTML = '';
}
function answerInput(reqId) { const val = $('ci-' + reqId).value; answer(reqId, val); }

async function sendMessage() {
  if (isRunning) return;
  const input = $('input').value.trim();
  const agent = $('agent-select').value;
  if (!input) return;
  addMsg('user', input);
  $('input').value = ''; $('input').style.height = 'auto';
  await api('/api/run', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({agent, input, long_term: $('long-term-cb').checked})});
  pendingAttachments = []; renderAttachments();
}

async function stopRun() { await api('/api/cancel', {method: 'POST'}); }
async function continueRun() {
  if (isRunning) return;
  await api('/api/continue', {method: 'POST'});
  $('continue-bar').classList.remove('show');
}

async function refreshStatus() {
  const d = await api('/api/status');
  if (d.error) return;
  const badge = $('mode-badge');
  badge.textContent = d.mode; badge.className = d.mode;
  $('device-info').textContent = d.mode === 'none'
    ? 'No device access — pair ADB or run as root'
    : `${d.device || 'unknown'} · Android ${d.android || '?'}`;
}
async function refreshAgents() {
  const d = await api('/api/agents');
  const sel = $('agent-select'); sel.innerHTML = '';
  for (const a of d.agents || []) {
    const o = document.createElement('option'); o.value = a.name; o.textContent = a.name;
    sel.appendChild(o);
  }
}
async function refreshSessions() {
  const d = await api('/api/sessions');
  sessions = d.sessions || [];
  const sel = $('session-select'); sel.innerHTML = '';
  for (const s of sessions) {
    const o = document.createElement('option'); o.value = s.id;
    o.textContent = s.title + (s.current ? ' ●' : '') + ` (${s.count})`;
    if (s.current) o.selected = true;
    sel.appendChild(o);
  }
}
async function loadMessages() {
  const d = await api('/api/session/messages');
  clearChat();
  for (const m of d.messages || []) addMsg(m.role === 'user' ? 'user' : 'agent', m.content);
  if (d.last_run_incomplete) $('continue-bar').classList.add('show');
}
async function switchSession(id) {
  await api('/api/sessions/switch', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({id})});
  await loadMessages(); await refreshSessions();
}
async function newSession() {
  const title = prompt('Session title (blank = auto):', '');
  if (title === null) return;
  await api('/api/sessions/new', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({title})});
  await loadMessages(); await refreshSessions();
}
async function renameSession() {
  const id = $('session-select').value;
  const s = sessions.find(x => x.id === id);
  const title = prompt('New title:', s?.title || '');
  if (title === null) return;
  await api('/api/sessions/rename', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({id, title})});
  await refreshSessions();
}
async function deleteSession() {
  const id = $('session-select').value;
  if (!confirm('Delete this session?')) return;
  await api('/api/sessions/delete', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({id})});
  await loadMessages(); await refreshSessions();
}

function updateModelOptions() {
  const sel = $('s-provider');
  if (!sel) return;
  const p = sel.value;
  const info = cachedProviders[p] || {};
  const models = info.models || [];
  const def = info.default_model || (models[0] || '');
  const dl = $('s-model-list');
  const inp = $('s-model');
  if (!dl || !inp) return;
  dl.innerHTML = '';
  for (const m of models) {
    const o = document.createElement('option');
    o.value = m;
    dl.appendChild(o);
  }
  // If the current model isn't a preset for the new provider, reset to its default.
  if (def && models.indexOf(inp.value) === -1) {
    inp.value = def;
  }
}

async function openSettings() {
  const d = await api('/api/settings');
  const s = d.settings || {}; const keys = s.keys || {};
  const providers = d.providers || {};
  cachedProviders = providers;
  const dp = d.effective_provider || s.default_provider || 'openai';
  const dm = d.effective_model || s.default_model || '';

  let providerOpts = '';
  for (const [k, v] of Object.entries(providers)) {
    providerOpts += `<option value="${k}" ${k === dp ? 'selected' : ''}>${esc(v.label || k)}</option>`;
  }
  const pInfo = providers[dp] || {};
  const models = pInfo.models || [];
  const selModel = dm || pInfo.default_model || (models[0] || '');
  let modelOpts = '';
  for (const m of models) {
    modelOpts += `<option value="${esc(m)}"></option>`;
  }

  let html = `<div class="modal">
    <h3>Settings</h3>
    <h4>🎯 Default Model</h4>
    <label>Default provider</label>
    <select id="s-provider" onchange="updateModelOptions()">${providerOpts}</select>
    <label>Default model <span style="color:var(--dim);font-size:10px;font-weight:400">(type any model name)</span></label>
    <input type="text" id="s-model" list="s-model-list" value="${esc(selModel)}" placeholder="e.g. gpt-4o-mini, claude-sonnet-4-5, or your custom model">
    <datalist id="s-model-list">${modelOpts}</datalist>
    <p style="font-size:11px;color:var(--dim)">Used by all built-in agents (Auto-Pilot, Vision, Communications). The list is only a suggestion — type any model name your provider supports. If the stored provider has no key, ARIA automatically uses the first provider that does.</p>
    <h4>🧠 AI Brain Improvements</h4>
    <label class="check"><input type="checkbox" id="s-brain" ${s.brain_improvements ? 'checked' : ''}>
      Save and reuse successful automation sequences</label>
    <label class="check"><input type="checkbox" id="s-adaptive" ${s.adaptive_thinking ? 'checked' : ''}>
      Adaptive thinking (auto-adjust effort)</label>
    <label>Thinking effort</label>
    <select id="s-effort">
      <option value="auto" ${s.thinking_effort==='auto'?'selected':''}>Auto (adaptive)</option>
      <option value="low" ${s.thinking_effort==='low'?'selected':''}>Low — fast, cheap</option>
      <option value="medium" ${s.thinking_effort==='medium'?'selected':''}>Medium — balanced</option>
      <option value="high" ${s.thinking_effort==='high'?'selected':''}>High — thorough</option>
    </select>
    <label>Max subagents (parallel helpers)</label>
    <input type="number" id="s-max-subs" value="${s.max_subagents || 5}" min="1" max="20">
    <h4>Safety</h4>
    <label class="check"><input type="checkbox" id="s-auto-confirm" ${s.auto_confirm ? 'checked' : ''}>
      Auto-confirm all actions <span style="color:var(--warning)">⚠</span></label>
    <label class="check"><input type="checkbox" id="s-dry-run" ${s.dry_run ? 'checked' : ''}>
      Dry run (plan only)</label>
    <label class="check"><input type="checkbox" id="s-supervisor" ${s.supervisor ? 'checked' : ''}>
      Supervisor verification</label>
    <h4>API Keys</h4>`;
  for (const p of ['openai', 'anthropic', 'gemini', 'deepseek', 'groq', 'openrouter', 'mistral']) {
    html += `<label>${p}</label>
             <input type="password" id="key-${p}" value="${esc(keys[p] || '')}" placeholder="sk-...">`;
  }
  html += `<div class="modal-buttons">
    <button class="btn-secondary" onclick="closeModal()">Cancel</button>
    <button class="btn-primary" onclick="saveSettings()">Save</button>
  </div></div>`;
  const m = document.createElement('div'); m.className = 'modal-bg'; m.innerHTML = html;
  $('modals').appendChild(m);
}

async function saveSettings() {
  const keys = {};
  for (const p of ['openai', 'anthropic', 'gemini', 'deepseek', 'groq', 'openrouter', 'mistral']) {
    const v = $('key-' + p).value.trim();
    if (v && !v.startsWith('•')) keys[p] = v;
  }
  await api('/api/settings', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({
      auto_confirm: $('s-auto-confirm').checked,
      dry_run: $('s-dry-run').checked,
      supervisor: $('s-supervisor').checked,
      brain_improvements: $('s-brain').checked,
      adaptive_thinking: $('s-adaptive').checked,
      thinking_effort: $('s-effort').value,
      max_subagents: parseInt($('s-max-subs').value) || 5,
      default_provider: $('s-provider').value,
      default_model: $('s-model').value,
      keys,
    })});
  closeModal(); toast('Settings saved');
}

let currentPluginTab = 'plugins';
async function openPlugins() {
  const d = await api('/api/plugins');
  const plugins = d.plugins || [];
  const files = d.files || [];
  const mcpData = await api('/api/mcp');
  const mcpServers = mcpData.servers || [];
  const readme = await api('/api/plugins/readme');
  let tabs = `<div class="tab-bar">
    <button class="${currentPluginTab==='plugins'?'active':''}" onclick="switchPluginTab('plugins')">Plugins (${plugins.length})</button>
    <button class="${currentPluginTab==='mcp'?'active':''}" onclick="switchPluginTab('mcp')">MCP (${mcpServers.length})</button>
    <button class="${currentPluginTab==='readme'?'active':''}" onclick="switchPluginTab('readme')">📖 How to build</button>
  </div>`;
  let body = '';
  if (currentPluginTab === 'plugins') {
    body = `<p>Plugin folder: <code>${esc(d.dir)}</code></p>
            <div class="plugin-actions" style="margin-bottom:8px">
              <button class="btn-primary btn-sm" onclick="importPlugin()">📥 Import</button>
              <button class="btn-secondary btn-sm" onclick="reloadPlugins()">↻ Reload</button>
            </div>`;
    if (plugins.length) {
      body += `<ul class="plugin-list">`;
      for (const p of plugins) {
        body += `<li><span class="name">${esc(p)}</span>
          <button class="btn-secondary btn-sm" onclick="editPlugin('${esc(p)}')">✏ Edit</button>
          <button class="btn-danger btn-sm" onclick="deletePlugin('${esc(p)}')">🗑</button>
        </li>`;
      }
      body += `</ul>`;
    } else { body += `<p><em>No plugins loaded</em></p>`; }
    if (files.length) {
      body += `<p style="font-size:11px;margin-top:12px">Files on disk: ${files.map(f => `<code>${esc(f)}</code>`).join(', ')}</p>`;
    }
  } else if (currentPluginTab === 'mcp') {
    body = `<p>MCP servers are defined here for future use.</p>
            <button class="btn-primary btn-sm" onclick="addMCPServer()">+ Add MCP Server</button>
            <table style="margin-top:12px">
              <thead><tr><th>Name</th><th>Command</th><th></th></tr></thead><tbody>`;
    for (const s of mcpServers) {
      body += `<tr><td>${esc(s.name)}</td><td><code>${esc(s.command)}</code></td>
        <td><button class="btn-danger btn-sm" onclick="delMCPServer('${esc(s.name)}')">🗑</button></td></tr>`;
    }
    if (!mcpServers.length) body += '<tr><td colspan="3"><em>no servers</em></td></tr>';
    body += `</tbody></table>`;
  } else {
    body = `<pre style="white-space:pre-wrap;font-family:var(--mono);font-size:11px;background:var(--panel2);padding:12px;border-radius:6px">${esc(readme.text || '')}</pre>`;
  }
  const m = document.createElement('div'); m.className = 'modal-bg';
  m.innerHTML = `<div class="modal" style="max-width:640px"><h3>Plugins & MCP</h3>${tabs}${body}
    <div class="modal-buttons"><button class="btn-secondary" onclick="closeModal()">Close</button></div></div>`;
  $('modals').appendChild(m);
}
function switchPluginTab(tab) { currentPluginTab = tab; closeModal(); openPlugins(); }

async function importPlugin() {
  const inp = document.createElement('input');
  inp.type = 'file'; inp.accept = '.py';
  inp.onchange = async () => {
    const f = inp.files[0]; if (!f) return;
    const reader = new FileReader();
    reader.onload = async () => {
      const content = reader.result;
      const res = await api('/api/plugins/import', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({filename: f.name, content}),
      });
      if (res.ok) { closeModal(); openPlugins(); toast('Imported: ' + f.name); }
      else toast('Failed: ' + (res.error || 'unknown'));
    };
    reader.readAsText(f);
  };
  inp.click();
}
async function editPlugin(name) {
  const d = await api(`/api/plugins/source?name=${encodeURIComponent(name)}`);
  if (d.error) { toast('Failed to load source'); return; }
  closeModal();
  const m = document.createElement('div'); m.className = 'modal-bg';
  m.innerHTML = `<div class="modal" style="max-width:720px">
    <h3>Edit plugin: ${esc(name)}</h3>
    <textarea id="plugin-editor" style="min-height:400px">${esc(d.source || '')}</textarea>
    <div class="modal-buttons">
      <button class="btn-secondary" onclick="closeModal()">Cancel</button>
      <button class="btn-primary" onclick="savePlugin('${esc(name)}')">Save & Reload</button>
    </div></div>`;
  $('modals').appendChild(m);
}
async function savePlugin(name) {
  const content = $('plugin-editor').value;
  const res = await api('/api/plugins/edit', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({name, content}),
  });
  if (res.ok) { closeModal(); openPlugins(); toast('Saved & reloaded'); }
  else toast('Failed: ' + (res.error || 'unknown'));
}
async function deletePlugin(name) {
  if (!confirm(`Delete plugin "${name}"?`)) return;
  const res = await api('/api/plugins/delete', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({name}),
  });
  if (res.ok) { closeModal(); openPlugins(); toast('Deleted'); }
  else toast('Failed: ' + (res.error || 'unknown'));
}
async function reloadPlugins() {
  await api('/api/plugins/reload', {method: 'POST'});
  closeModal(); openPlugins();
}
async function addMCPServer() {
  const name = prompt('Server name:'); if (!name) return;
  const command = prompt('Command:'); if (!command) return;
  const argsStr = prompt('Args (space-separated, optional):', '');
  const args = argsStr ? argsStr.split(/\s+/) : [];
  await api('/api/mcp/add', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({name, command, args})});
  closeModal(); openPlugins();
}
async function delMCPServer(name) {
  if (!confirm(`Delete MCP server "${name}"?`)) return;
  await api('/api/mcp/delete', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({name})});
  closeModal(); openPlugins();
}

async function openLearnings() {
  const d = await api('/api/learnings');
  const items = d.learnings || [];
  let body = `<p>${items.length} learned approaches. ARIA uses these to speed up similar future tasks.</p>`;
  if (items.length) {
    body += '<table><thead><tr><th>Input</th><th>Tools</th><th>Used</th><th></th></tr></thead><tbody>';
    for (const it of items.slice(0, 30)) {
      const tools = (it.tools || []).map(t => t.name).slice(0, 5).join(', ');
      body += `<tr>
        <td style="max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(it.input || '')}</td>
        <td><code style="font-size:10px">${esc(tools)}</code></td>
        <td>${it.use_count || 1}×</td>
        <td><button class="btn-danger btn-sm" onclick="deleteLearning('${esc(it.key || '')}')">🗑</button></td>
      </tr>`;
    }
    body += '</tbody></table>';
  }
  const m = document.createElement('div'); m.className = 'modal-bg';
  m.innerHTML = `<div class="modal" style="max-width:720px">
    <h3>🧠 Learned Approaches</h3>${body}
    <div class="modal-buttons"><button class="btn-secondary" onclick="closeModal()">Close</button></div>
  </div>`;
  $('modals').appendChild(m);
}
async function deleteLearning(key) {
  if (!key) return;
  await api('/api/learnings/delete', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({key})});
  closeModal(); openLearnings();
}

async function openSchedules() {
  const d = await api('/api/schedules');
  const rows = (d.schedules || []).map(s => `<tr>
    <td>${esc(s.run_at.replace('T', ' ').slice(0, 16))}</td>
    <td>${esc(s.agent)}</td>
    <td>${esc(s.repeat)}</td>
    <td>${esc(s.status)}</td>
    <td><button class="btn-danger btn-sm" onclick="delSchedule('${s.id}')">✕</button></td>
  </tr>`).join('');
  const m = document.createElement('div'); m.className = 'modal-bg';
  m.innerHTML = `<div class="modal" style="max-width:640px">
    <h3>Scheduled Tasks</h3>
    <table><thead><tr><th>When</th><th>Agent</th><th>Repeat</th><th>Status</th><th></th></tr></thead>
    <tbody>${rows || '<tr><td colspan="5"><em>no schedules</em></td></tr>'}</tbody></table>
    <div class="modal-buttons">
      <button class="btn-primary" onclick="newSchedule()">+ New</button>
      <button class="btn-secondary" onclick="closeModal()">Close</button>
    </div></div>`;
  $('modals').appendChild(m);
}
async function newSchedule() {
  const agent = prompt('Agent name:', 'Android Auto-Pilot'); if (!agent) return;
  const input = prompt('Task input:'); if (!input) return;
  const when = prompt('When (YYYY-MM-DD HH:MM or "in 5m"):', 'in 5m'); if (!when) return;
  const repeat = prompt('Repeat: none / hourly / daily / weekly', 'none') || 'none';
  await api('/api/schedules/new', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({agent, input, run_at: when, repeat})});
  closeModal(); openSchedules();
}
async function delSchedule(id) {
  await api('/api/schedules/delete', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({id})});
  closeModal(); openSchedules();
}

function closeModal() { const m = $('modals'); if (m.lastChild) m.removeChild(m.lastChild); }

$('input').addEventListener('input', function() {
  this.style.height = 'auto';
  this.style.height = Math.min(this.scrollHeight, 180) + 'px';
});
$('input').addEventListener('keydown', function(e) {
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendMessage(); }
});

async function init() {
  await refreshStatus(); await refreshAgents();
  await refreshSessions(); await loadMessages();
  if (typeof mermaid !== 'undefined') { try { mermaid.initialize({startOnLoad: false}); } catch(e){} }
  poll();
  setInterval(refreshStatus, 5000);
  setInterval(refreshSessions, 15000);
}
init();
</script>
</body>
</html>'''


class WebServer:
    def __init__(self, device, agent, bus, confirm, schedules, plugins,
                 learnings, attachments, mcp, port=DEFAULT_PORT):
        self.device = device; self.agent = agent; self.bus = bus
        self.confirm = confirm; self.schedules = schedules; self.plugins = plugins
        self.learnings = learnings; self.attachments = attachments; self.mcp = mcp
        self.port = port

    def make_handler(self):
        srv = self
        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            def log_message(self, *a): pass
            def _json(self, data, code=200):
                b = json.dumps(data, default=str).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(b)
            def _body(self):
                n = int(self.headers.get("Content-Length", 0) or 0)
                if not n: return {}
                try: return json.loads(self.rfile.read(n).decode("utf-8"))
                except Exception: return {}
            def do_GET(self):
                p = urlparse(self.path); path = p.path; qs = parse_qs(p.query)
                if path in ("/", "/index.html"):
                    b = WEB_HTML.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(b)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers(); self.wfile.write(b); return
                if path == "/api/poll":
                    since = int(qs.get("since", ["0"])[0])
                    timeout = int(qs.get("timeout", ["25"])[0])
                    events, nid = srv.bus.poll(since, timeout)
                    self._json({"events": events, "next_id": nid}); return
                if path == "/api/status":
                    d = srv.device
                    self._json({"mode": d.mode,
                                "device": d.info.get("model", "") if d.mode != "none" else "",
                                "android": d.info.get("android", ""),
                                "serial": d.serial, "termux": _is_termux()}); return
                if path == "/api/sessions":
                    out = []
                    for s in srv.agent.sessions.list_all():
                        out.append({"id": s.id, "title": s.title,
                                    "current": s.id == srv.agent.sessions.current_id,
                                    "count": len(s.messages)})
                    self._json({"sessions": out}); return
                if path == "/api/session/messages":
                    ses = srv.agent.sessions.current()
                    self._json({"messages": ses.messages if ses else [],
                                "last_run_incomplete": ses.last_run_incomplete if ses else False}); return
                if path == "/api/agents":
                    out = [{"name": n, "description": srv.agent.agents.get(n, {}).get("description", "")}
                           for n in srv.agent.get_agent_names()]
                    self._json({"agents": out}); return
                if path == "/api/settings":
                    s = dict(srv.agent.settings)
                    keys = dict(s.get("keys") or {})
                    s["keys"] = {p: ("•" * 10 if keys.get(p) else "") for p in PROVIDERS}
                    providers_info = {k: {"label": v.get("label", k),
                                           "default_model": v.get("default_model", ""),
                                           "models": v.get("models", [])}
                                       for k, v in PROVIDERS.items()}
                    eff_provider = srv.agent.get_default_provider()
                    eff_model = srv.agent.get_default_model(eff_provider)
                    self._json({"settings": s, "providers": providers_info,
                                "effective_provider": eff_provider,
                                "effective_model": eff_model}); return
                if path == "/api/plugins":
                    self._json({"plugins": sorted(srv.plugins.by_name),
                                "dir": PLUGINS_DIR, "errors": srv.plugins.errors,
                                "files": srv.plugins.list_files()}); return
                if path == "/api/plugins/readme":
                    self._json({"text": PLUGIN_README}); return
                if path == "/api/plugins/source":
                    name = qs.get("name", [""])[0]
                    src = srv.plugins.get_plugin_source(name)
                    if src is None: self._json({"error": "not found"}, 404); return
                    self._json({"source": src}); return
                if path == "/api/mcp":
                    self._json({"servers": srv.mcp.list()}); return
                if path == "/api/schedules":
                    self._json({"schedules": srv.schedules.all()}); return
                if path == "/api/learnings":
                    items = []
                    for k, v in srv.learnings.learnings.items():
                        e = dict(v); e["key"] = k; items.append(e)
                    items.sort(key=lambda x: x.get("ts", ""), reverse=True)
                    self._json({"learnings": items}); return
                self.send_response(404); self.end_headers()
            def do_POST(self):
                path = urlparse(self.path).path; data = self._body()
                if path == "/api/run":
                    agent = data.get("agent", "Android Auto-Pilot")
                    inp = data.get("input", "")
                    lt = bool(data.get("long_term", False))
                    srv.agent.run_agent(agent, inp, lambda out: None, long_term=lt)
                    self._json({"ok": True}); return
                if path == "/api/cancel":
                    srv.agent.cancel_current(); self._json({"ok": True}); return
                if path == "/api/continue":
                    agent = srv.agent._last_agent_name or "Android Auto-Pilot"
                    srv.agent.run_agent(agent,
                        "Continue from where you left off. Finish the task you were working on.",
                        lambda out: None)
                    self._json({"ok": True}); return
                if path == "/api/confirm":
                    ok = srv.confirm.answer(data.get("req_id", ""), data.get("value"))
                    self._json({"ok": ok}); return
                if path == "/api/upload":
                    try:
                        name = data.get("name", "file"); mime = data.get("type", "")
                        b64 = data.get("data", ""); raw = base64.b64decode(b64)
                        meta = srv.attachments.add(name, mime, raw)
                        self._json({"id": meta["id"], "name": meta["name"],
                                    "size": meta["size"], "mime": meta["mime"]}); return
                    except Exception as e: self._json({"error": str(e)}, 400); return
                if path == "/api/session/attach":
                    ses = srv.agent.sessions.current()
                    if ses and data.get("id"):
                        if data["id"] not in ses.attachments:
                            ses.attachments.append(data["id"])
                            if len(ses.attachments) > 30: ses.attachments = ses.attachments[-30:]
                            srv.agent.sessions.save()
                    self._json({"ok": True}); return
                if path == "/api/sessions/new":
                    s = srv.agent.sessions.create(title=data.get("title", ""))
                    self._json({"id": s.id}); return
                if path == "/api/sessions/switch":
                    self._json({"ok": srv.agent.sessions.switch(data.get("id", ""))}); return
                if path == "/api/sessions/rename":
                    self._json({"ok": srv.agent.sessions.rename(data.get("id", ""), data.get("title", ""))}); return
                if path == "/api/sessions/delete":
                    self._json({"ok": srv.agent.sessions.delete(data.get("id", ""))}); return
                if path == "/api/settings":
                    s = srv.agent.settings
                    for k in ("auto_confirm", "dry_run", "supervisor",
                              "brain_improvements", "adaptive_thinking"):
                        if k in data: s[k] = bool(data[k])
                    if "thinking_effort" in data: s["thinking_effort"] = data["thinking_effort"]
                    if "max_subagents" in data:
                        try: s["max_subagents"] = max(1, min(20, int(data["max_subagents"])))
                        except Exception: pass
                    if "default_provider" in data:
                        p = str(data["default_provider"] or "").strip()
                        if p in PROVIDERS:
                            s["default_provider"] = p
                    if "default_model" in data:
                        s["default_model"] = str(data["default_model"] or "").strip()
                    if "keys" in data and isinstance(data["keys"], dict):
                        cur = dict(s.get("keys") or {})
                        for p, v in data["keys"].items():
                            if v and not v.startswith("•"): cur[p] = v
                        s["keys"] = cur
                    srv.agent.save_settings()
                    srv.agent.apply_defaults_to_agents()
                    srv.confirm.auto_yes = bool(s.get("auto_confirm", False))
                    self._json({"ok": True}); return
                if path == "/api/plugins/reload":
                    srv.plugins.load_all()
                    self._json({"plugins": sorted(srv.plugins.by_name)}); return
                if path == "/api/plugins/import":
                    ok, msg = srv.plugins.import_from_content(
                        data.get("filename", "plugin.py"), data.get("content", ""))
                    self._json({"ok": ok, "msg": msg,
                                "plugins": sorted(srv.plugins.by_name)}); return
                if path == "/api/plugins/edit":
                    name = data.get("name", "")
                    src = srv.plugins.get_plugin_source(name)
                    if src is None: self._json({"ok": False, "error": "plugin not found"}, 404); return
                    path_ = srv.plugins.files.get(name)
                    ok, msg = srv.plugins.import_from_content(
                        os.path.basename(path_), data.get("content", ""))
                    self._json({"ok": ok, "msg": msg}); return
                if path == "/api/plugins/delete":
                    ok, msg = srv.plugins.delete_plugin(data.get("name", ""))
                    self._json({"ok": ok, "msg": msg}); return
                if path == "/api/mcp/add":
                    srv.mcp.add(data.get("name", ""), data.get("command", ""),
                                 data.get("args"), data.get("env"))
                    self._json({"ok": True}); return
                if path == "/api/mcp/delete":
                    self._json({"ok": srv.mcp.remove(data.get("name", ""))}); return
                if path == "/api/schedules/new":
                    try:
                        run_at = data.get("run_at", "")
                        m = re.match(r"in\s+(\d+)\s*([mh])", str(run_at).lower())
                        if m:
                            n, unit = int(m.group(1)), m.group(2)
                            dt = datetime.now() + (timedelta(minutes=n) if unit == "m" else timedelta(hours=n))
                            run_at = dt.isoformat(timespec="seconds")
                        else:
                            try:
                                dt = datetime.strptime(run_at.replace("T", " ")[:16], "%Y-%m-%d %H:%M")
                                run_at = dt.isoformat(timespec="seconds")
                            except Exception: pass
                        s = srv.schedules.add(agent=data.get("agent", "Android Auto-Pilot"),
                                               input_=data.get("input", ""),
                                               run_at=run_at, repeat=data.get("repeat", "none"))
                        self._json({"ok": True, "id": s["id"]}); return
                    except Exception as e:
                        self._json({"ok": False, "error": str(e)}, 400); return
                if path == "/api/schedules/delete":
                    srv.schedules.remove(data.get("id", "")); self._json({"ok": True}); return
                if path == "/api/learnings/delete":
                    self._json({"ok": srv.learnings.remove(data.get("key", ""))}); return
                self.send_response(404); self.end_headers()
        return H

    def serve_forever(self):
        return ThreadingHTTPServer(("127.0.0.1", self.port), self.make_handler())

# ============================================================================
# HOME SHORTCUT + BROWSER + MAIN
# ============================================================================
def install_home_shortcut(script_path):
    os.makedirs(SHORTCUTS_DIR, exist_ok=True)
    sh = os.path.join(SHORTCUTS_DIR, "aria.sh")
    try:
        with open(sh, "w") as f:
            f.write("#!/data/data/com.termux/files/usr/bin/sh\n")
            f.write(f"cd {os.path.dirname(os.path.abspath(script_path))}\n")
            f.write(f"exec python3 {os.path.abspath(script_path)}\n")
        os.chmod(sh, 0o755)
        print(f"[{BRAND}] shortcut: {sh}", file=sys.stderr)
    except Exception as e: print(f"[{BRAND}] shortcut failed: {e}", file=sys.stderr)

def open_browser(url):
    try:
        if _which("termux-open-url"):
            subprocess.Popen(["termux-open-url", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); return
        if _which("am"):
            subprocess.Popen(["am", "start", "-a", "android.intent.action.VIEW", "-d", url],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); return
        webbrowser.open(url)
    except Exception as e:
        print(f"[{BRAND}] browser: {e}", file=sys.stderr)
        print(f"[{BRAND}] open manually: {url}", file=sys.stderr)

def print_pairing_guide():
    print(f"""
╭──────────────────────────────────────────────────────────╮
│  {BRAND}: no device access — here's how to connect        │
╰──────────────────────────────────────────────────────────╯

  ROOT: nothing to do — su will be auto-detected

  NON-ROOT (Wireless Debugging, Android 11+):
    1. Settings → Developer options → Wireless debugging → ON
    2. Tap "Pair device with pairing code"
    3. Note the 6-digit code and port
    4. In Termux: adb pair localhost:<pair_port>
    5. Note the debug port, then: adb connect localhost:<debug_port>
    6. Restart ARIA
""", file=sys.stderr)

def headless(agent, confirm, agent_name, user_input):
    confirm.auto_yes = True
    done = threading.Event(); result = {"out": ""}
    def cb(out): result["out"] = out; done.set()
    agent.run_agent(agent_name, user_input, cb)
    done.wait(timeout=900)
    print(result["out"]); return 0

def selftest():
    print(f"{VERSION} — selftest")
    print("=" * 60)
    print(f"\n[1] Environment")
    print(f"    termux={_is_termux()} requests={REQUESTS_OK} Pillow={PIL_OK} ET={ET_OK}")
    print(f"\n[2] Device")
    d = AndroidDevice(); print(f"    mode={d.mode} info={d.info}")
    print(f"\n[3] Tools")
    names = [t["name"] for t in ANDROID_TOOLS]
    assert len(names) == len(set(names)), "duplicate tool names"
    print(f"    {len(names)} unique tools")
    new_tools = ["list_attachments", "read_attachment", "view_attachment",
                  "spawn_subagent", "spawn_subagent_batch",
                  "create_chart", "create_diagram", "create_html_view",
                  "open_app_connector", "list_app_connectors",
                  "recall_similar_tasks"]
    for r in new_tools: assert r in names, f"missing new tool: {r}"
    print(f"    all {len(new_tools)} new feature tools present")
    print(f"\n[4] Learning store")
    ls = LearningStore(); print(f"    {len(ls.learnings)} learned approaches")
    print(f"\n[5] Attachments")
    a = AttachmentStore(); print(f"    {len(a.list())} attachments on disk")
    print(f"\n[6] MCP")
    mcp = MCPManager(); print(f"    {len(mcp.list())} configured servers")
    print(f"\n[7] Plugins")
    pm = PluginManager()
    print(f"    {len(pm.by_name)} loaded, {len(pm.list_files())} files")
    print(f"\n[8] App connectors")
    print(f"    {len(APP_CONNECTORS)} built-in: {list(APP_CONNECTORS.keys())}")
    print(f"\n[9] Adaptive thinking")
    am = AgentManager(d, EventBus(), ConfirmationBroker(EventBus()), pm, ls, a, mcp)
    for inp in ["hi", "take a screenshot", "analyze my browsing history and plan improvements"]:
        eff = am._compute_thinking_effort(inp)
        print(f"    '{inp[:40]}...' → {eff}")
    print(f"\n[10] Effective default provider/model")
    print(f"    provider={am.get_default_provider()} model={am.get_default_model()}")
    print(f"\n{BRAND} selftest complete.")
    return 0

def main():
    parser = argparse.ArgumentParser(description=f"{BRAND} — {TAGLINE}")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--agent", default="Android Auto-Pilot")
    parser.add_argument("--input", default="")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--no-shortcut", action="store_true")
    parser.add_argument("--pair", nargs=2, metavar=("PORT", "CODE"))
    parser.add_argument("--connect", type=int, metavar="PORT")
    args = parser.parse_args()
    if args.selftest: return selftest()
    if args.pair:
        d = AndroidDevice()
        port, code = args.pair
        print(f"[{BRAND}] pairing on port {port}...", file=sys.stderr)
        ok, msg = d.pair_wireless(int(port), code)
        print(msg, file=sys.stderr)
        if not ok: return 1
        if args.connect:
            print(f"[{BRAND}] connecting on port {args.connect}...", file=sys.stderr)
            ok2, msg2 = d.connect_wireless(args.connect)
            print(msg2, file=sys.stderr); return 0 if ok2 else 1
        return 0
    print(f"\n{BRAND} v{VERSION}", file=sys.stderr)
    print(f"{TAGLINE}\n", file=sys.stderr)
    device = AndroidDevice()
    print(f"[{BRAND}] device: {device}", file=sys.stderr)
    if device.mode == "none": print_pairing_guide()
    bus = EventBus(); confirm = ConfirmationBroker(bus)
    plugins = PluginManager(); learnings = LearningStore()
    attachments = AttachmentStore(); mcp = MCPManager()
    agent = AgentManager(device, bus, confirm, plugins, learnings, attachments, mcp)
    confirm.auto_yes = bool(agent.settings.get("auto_confirm", False))
    schedules = ScheduleStore()
    scheduler = Scheduler(schedules, agent, bus)
    if args.headless:
        if not args.input:
            print("--headless requires --input", file=sys.stderr); return 1
        return headless(agent, confirm, args.agent, args.input)
    scheduler.start()
    web = WebServer(device, agent, bus, confirm, schedules, plugins,
                     learnings, attachments, mcp, args.port)
    server = web.serve_forever()
    url = f"http://127.0.0.1:{args.port}/"
    print(f"[{BRAND}] UI: {url}", file=sys.stderr)
    print(f"[{BRAND}] plugins: {len(plugins.by_name)} · "
          f"learnings: {len(learnings.learnings)} · "
          f"attachments: {len(attachments.list())} · "
          f"MCP: {len(mcp.list())}", file=sys.stderr)
    print(f"[{BRAND}] default model: {agent.get_default_provider()}/{agent.get_default_model()}",
          file=sys.stderr)
    if not args.no_shortcut: install_home_shortcut(__file__)
    if not args.no_browser: open_browser(url)
    print(f"[{BRAND}] Ctrl+C to stop\n", file=sys.stderr)
    try: server.serve_forever()
    except KeyboardInterrupt:
        print(f"\n[{BRAND}] shutting down...", file=sys.stderr)
        scheduler.stop(); server.shutdown()
    return 0

if __name__ == "__main__":
    sys.exit(main())