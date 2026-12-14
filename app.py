#!/usr/bin/env python3
"""
TMEX 2028.0 — Termux AI Automation Agent for Android 11+
Root (su) and non-root (Wireless Debugging ADB on localhost) supported.

Usage:
    python3 tmex.py                          # web UI
    python3 tmex.py --headless --input "..." # single run, no UI
    python3 tmex.py --selftest               # offline sanity checks
    python3 tmex.py --port 8780              # custom port
"""
import os, sys, re, json, time, uuid, queue, shlex, shutil, signal, socket
import base64, hashlib, threading, subprocess, tempfile, argparse, platform
import logging, webbrowser
from datetime import datetime, timedelta
from collections import OrderedDict
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

try:
    import requests
    REQUESTS_AVAILABLE = True
except ImportError:
    REQUESTS_AVAILABLE = False

try:
    from PIL import Image as _PILImage
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False

try:
    import xml.etree.ElementTree as ET
    ET_AVAILABLE = True
except ImportError:
    ET_AVAILABLE = False

try:
    import schedule as _schedule  # noqa
    SCHEDULE_LIB = True
except ImportError:
    SCHEDULE_LIB = False

try:
    import aiohttp  # noqa
    AIOHTTP_AVAILABLE = True
except ImportError:
    AIOHTTP_AVAILABLE = False

# ============================================================================
# CONSTANTS
# ============================================================================
VERSION = "2028.0"

BASE_DIR = os.path.expanduser("~/.ai_agents_2027")
CONFIG_FILE = os.path.join(BASE_DIR, "agents.json")
SETTINGS_FILE = os.path.join(BASE_DIR, "settings.json")
SESSIONS_FILE = os.path.join(BASE_DIR, "sessions.json")
HISTORY_FILE = os.path.join(BASE_DIR, "history.json")
SCHEDULES_FILE = os.path.join(BASE_DIR, "schedules.json")
AUDIT_FILE = os.path.join(BASE_DIR, "audit.log")
PLUGIN_DIR = os.path.join(BASE_DIR, "plugins")
LOG_FILE = os.path.join(BASE_DIR, "app.log")

for _d in (BASE_DIR, PLUGIN_DIR):
    os.makedirs(_d, exist_ok=True)

logging.basicConfig(filename=LOG_FILE, level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s")

WEB_PORT_DEFAULT = 8780

PROVIDER_META = {
    "openai": {
        "label": "OpenAI", "default_model": "gpt-4o-mini",
        "models": ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "gpt-4.1",
                   "o4-mini", "o3-mini"],
        "vision_models": ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini",
                          "gpt-4.1", "gpt-4-turbo", "o1", "o3"],
        "key_url": "https://platform.openai.com/api-keys",
        "key_env": "OPENAI_API_KEY", "adapter": "openai"},
    "anthropic": {
        "label": "Anthropic", "default_model": "claude-sonnet-4-5",
        "models": ["claude-sonnet-4-5", "claude-opus-4-1",
                   "claude-haiku-4-5", "claude-3-5-sonnet-latest"],
        "vision_models": ["claude-sonnet-4-5", "claude-opus-4-1",
                          "claude-haiku-4-5", "claude-3-5-sonnet-latest"],
        "key_url": "https://console.anthropic.com/settings/keys",
        "key_env": "ANTHROPIC_API_KEY", "adapter": "anthropic"},
    "gemini": {
        "label": "Google Gemini", "default_model": "gemini-2.0-flash",
        "models": ["gemini-2.0-flash", "gemini-1.5-flash-latest",
                   "gemini-1.5-pro-latest"],
        "vision_models": ["gemini-2.0-flash", "gemini-1.5-flash-latest",
                          "gemini-1.5-pro-latest"],
        "key_url": "https://aistudio.google.com/app/apikey",
        "key_env": "GEMINI_API_KEY", "adapter": "gemini"},
    "deepseek": {
        "label": "DeepSeek", "default_model": "deepseek-chat",
        "models": ["deepseek-chat", "deepseek-reasoner"], "vision_models": [],
        "key_url": "https://platform.deepseek.com/api_keys",
        "key_env": "DEEPSEEK_API_KEY", "adapter": "openai",
        "base_url": "https://api.deepseek.com/chat/completions"},
    "groq": {
        "label": "Groq", "default_model": "llama-3.3-70b-versatile",
        "models": ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"],
        "vision_models": [],
        "key_url": "https://console.groq.com/keys",
        "key_env": "GROQ_API_KEY", "adapter": "openai",
        "base_url": "https://api.groq.com/openai/v1/chat/completions"},
    "openrouter": {
        "label": "OpenRouter", "default_model": "openai/gpt-4o-mini",
        "models": ["openai/gpt-4o-mini", "anthropic/claude-3.5-sonnet",
                   "google/gemini-flash-1.5", "deepseek/deepseek-chat"],
        "vision_models": ["openai/gpt-4o-mini", "openai/gpt-4o",
                          "anthropic/claude-3.5-sonnet"],
        "key_url": "https://openrouter.ai/keys",
        "key_env": "OPENROUTER_API_KEY", "adapter": "openai",
        "base_url": "https://openrouter.ai/api/v1/chat/completions"},
    "mistral": {
        "label": "Mistral", "default_model": "mistral-small-latest",
        "models": ["mistral-small-latest", "mistral-large-latest"],
        "vision_models": ["pixtral-12b-2409"],
        "key_url": "https://console.mistral.ai/api-keys/",
        "key_env": "MISTRAL_API_KEY", "adapter": "openai",
        "base_url": "https://api.mistral.ai/v1/chat/completions"},
}

# ============================================================================
# HELPERS
# ============================================================================
def has_tool(name):
    return shutil.which(name) is not None

def shlex_quote(s):
    return shlex.quote(str(s))

def atomic_write_text(path, text, mode=None):
    d = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp_", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text or "")
            f.flush()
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
    atomic_write_text(path, json.dumps(data, indent=2, ensure_ascii=False), mode=mode)

def redact(text):
    if not text: return text
    return re.sub(r"(sk-[A-Za-z0-9_\-]{8,}|ghp_\w{20,}|xoxb-\w{10,}|"
                  r"AKIA[0-9A-Z]{16})", "[REDACTED]", str(text))

def _safe_filename(name):
    return re.sub(r"[^\w\-.]", "_", str(name)) or "agent"

def _sanitize_tool_name(name):
    s = re.sub(r"[^a-zA-Z0-9_-]", "_", str(name or ""))
    return s or "tool"

def _model_supports_vision(provider, model):
    if not provider or not model: return False
    return model in PROVIDER_META.get(provider, {}).get("vision_models", [])

def _encode_image_for_vision(image_bytes, max_width=1024):
    if not image_bytes:
        raise ValueError("empty image data")
    if PIL_AVAILABLE:
        try:
            import io
            img = _PILImage.open(io.BytesIO(image_bytes))
            if img.mode not in ("RGB", "L"): img = img.convert("RGB")
            if img.width > max_width:
                ratio = max_width / img.width
                img = img.resize((max_width, max(1, int(img.height * ratio))),
                                 _PILImage.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format="PNG", optimize=True)
            png = buf.getvalue()
            if len(png) <= 1_000_000:
                return base64.b64encode(png).decode("ascii"), "image/png"
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=85, optimize=True)
            return base64.b64encode(buf.getvalue()).decode("ascii"), "image/jpeg"
        except Exception as e:
            raise ValueError(f"Failed to encode image: {e}")
    if len(image_bytes) > 1_500_000:
        raise ValueError("Image too large and Pillow not installed. Run: pip install Pillow")
    return base64.b64encode(image_bytes).decode("ascii"), "image/png"

def is_termux():
    return ("com.termux" in os.environ.get("PREFIX", "")
            or os.path.exists("/data/data/com.termux"))

def has_display():
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))

# ============================================================================
# SYSTEM INFO
# ============================================================================
class SystemInfo:
    _cache = None

    @classmethod
    def detect(cls, refresh=False):
        if cls._cache and not refresh: return cls._cache
        info = {
            "os": platform.system(), "release": platform.release(),
            "arch": platform.machine(),
            "termux": is_termux(),
            "android": "ANDROID_ROOT" in os.environ or is_termux(),
            "is_root": (os.geteuid() == 0) if hasattr(os, "geteuid") else False,
            "display": has_display(),
            "tools": {t: bool(shutil.which(t)) for t in
                      ["adb", "su", "termux-api", "termux-notification",
                       "termux-clipboard-set", "termux-clipboard-get",
                       "termux-sms-send", "termux-tts-speak", "termux-toast",
                       "termux-location", "termux-camera-photo", "python3"]},
        }
        cls._cache = info
        return info

    @classmethod
    def display_short(cls):
        i = cls.detect()
        return (f"{i['os']} {i['release']} · {'root' if i['is_root'] else 'user'}"
                f" · {'termux' if i['termux'] else 'no-termux'}")

# ============================================================================
# DEVICE ABSTRACTION (root su + non-root ADB on localhost)
# ============================================================================
class AndroidDevice:
    """Detects device state and routes shell/file operations accordingly.

    Modes:
        root   — `su -c` shell, full filesystem access, direct commands
        adb    — `adb -s <serial> shell` (Wireless Debugging on localhost)
        none   — no access (UI shows instructions)
    """
    def __init__(self):
        self.mode = "none"
        self.serial = None
        self.device_info = {}
        self._detect()

    def _detect(self):
        if self._has_root():
            self.mode = "root"
        elif self._has_adb():
            self.mode = "adb"
        if self.mode != "none":
            self._load_info()

    def _has_root(self):
        if not shutil.which("su"): return False
        try:
            r = subprocess.run(["su", "-c", "id"], capture_output=True,
                                text=True, timeout=4)
            return "uid=0" in r.stdout
        except Exception:
            return False

    def _has_adb(self):
        if not shutil.which("adb"): return False
        try:
            r = subprocess.run(["adb", "devices"], capture_output=True,
                                text=True, timeout=5)
            for line in r.stdout.splitlines():
                if "\tdevice" in line and not line.startswith("List"):
                    self.serial = line.split("\t")[0]
                    return True
        except Exception:
            pass
        return False

    def _load_info(self):
        info = {}
        for key, prop in [("model", "ro.product.model"),
                           ("manufacturer", "ro.product.manufacturer"),
                           ("android", "ro.build.version.release"),
                           ("sdk", "ro.build.version.sdk")]:
            ok, out = self.shell(f"getprop {prop}")
            if ok: info[key] = out.strip()
        self.device_info = info

    def shell(self, cmd, timeout=30):
        if self.mode == "root":
            return self._su(cmd, timeout)
        elif self.mode == "adb":
            return self._adb_shell(cmd, timeout)
        return False, "No root or ADB access. Pair via Wireless Debugging."

    def _su(self, cmd, timeout):
        try:
            r = subprocess.run(["su", "-c", cmd], capture_output=True,
                                text=True, timeout=timeout)
            out = r.stdout or ""
            if r.returncode != 0 and r.stderr:
                out += r.stderr
            return r.returncode == 0, out
        except subprocess.TimeoutExpired:
            return False, f"Timeout ({timeout}s)"
        except Exception as e:
            return False, f"{type(e).__name__}: {e}"

    def _adb_shell(self, cmd, timeout):
        try:
            r = subprocess.run(["adb", "-s", self.serial, "shell", cmd],
                                capture_output=True, text=True, timeout=timeout)
            out = r.stdout or ""
            if r.returncode != 0 and r.stderr:
                out += r.stderr
            return r.returncode == 0, out
        except subprocess.TimeoutExpired:
            return False, f"Timeout ({timeout}s)"
        except Exception as e:
            return False, f"{type(e).__name__}: {e}"

    def screenshot_bytes(self):
        if self.mode == "root":
            try:
                r = subprocess.run(["su", "-c", "screencap -p"],
                                    capture_output=True, timeout=15)
                if r.returncode == 0 and r.stdout[:8] == b'\x89PNG\r\n\x1a\n':
                    return r.stdout
            except Exception:
                pass
        elif self.mode == "adb":
            try:
                r = subprocess.run(["adb", "-s", self.serial, "exec-out",
                                     "screencap", "-p"],
                                    capture_output=True, timeout=15)
                if r.returncode == 0 and r.stdout[:8] == b'\x89PNG\r\n\x1a\n':
                    return r.stdout
                self.shell("screencap -p /sdcard/_tmex_screen.png")
                tmp = tempfile.mktemp(suffix=".png")
                subprocess.run(["adb", "-s", self.serial, "pull",
                                 "/sdcard/_tmex_screen.png", tmp],
                                capture_output=True, timeout=15)
                if os.path.exists(tmp):
                    data = open(tmp, "rb").read()
                    os.remove(tmp)
                    if data[:8] == b'\x89PNG\r\n\x1a\n':
                        return data
            except Exception:
                pass
        return None

    def ui_dump(self):
        ok, out = self.shell("uiautomator dump /sdcard/_tmex_ui.xml && cat /sdcard/_tmex_ui.xml")
        if ok and out.strip().startswith("<?xml"):
            return out
        self.shell("uiautomator dump /sdcard/window_dump.xml")
        if self.mode == "adb":
            tmp = tempfile.mktemp(suffix=".xml")
            subprocess.run(["adb", "-s", self.serial, "pull",
                             "/sdcard/window_dump.xml", tmp],
                            capture_output=True, timeout=10)
            if os.path.exists(tmp):
                try:
                    return open(tmp, encoding="utf-8", errors="replace").read()
                finally:
                    try: os.remove(tmp)
                    except Exception: pass
        elif self.mode == "root":
            try:
                return open("/sdcard/window_dump.xml",
                            encoding="utf-8", errors="replace").read()
            except Exception:
                pass
        return ""

    def find_elements(self, text=None, resource_id=None,
                       class_name=None, package=None):
        xml = self.ui_dump()
        if not xml or not ET_AVAILABLE:
            return []
        try:
            root = ET.fromstring(xml)
        except Exception:
            return []
        results = []
        for node in root.iter("node"):
            a = node.attrib
            if text is not None and text not in (a.get("text", "") or ""):
                continue
            if resource_id and a.get("resource-id", "") != resource_id:
                continue
            if class_name and a.get("class", "") != class_name:
                continue
            if package and a.get("package", "") != package:
                continue
            bounds = a.get("bounds", "")
            m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds)
            if not m:
                continue
            x1, y1, x2, y2 = map(int, m.groups())
            results.append({
                "text": a.get("text", ""), "resource_id": a.get("resource-id", ""),
                "class": a.get("class", ""), "package": a.get("package", ""),
                "bounds": (x1, y1, x2, y2),
                "center": ((x1 + x2) // 2, (y1 + y2) // 2),
                "clickable": a.get("clickable", "false") == "true",
            })
        return results

    def click_element(self, text=None, resource_id=None, class_name=None, index=0):
        matches = self.find_elements(text=text, resource_id=resource_id,
                                      class_name=class_name)
        if not matches:
            return False, f"No element matching {text=!r} {resource_id=!r}"
        if index >= len(matches):
            return False, f"Only {len(matches)} matches, wanted index {index}"
        el = matches[index]
        cx, cy = el["center"]
        self.shell(f"input tap {cx} {cy}")
        return True, f"Tapped ({cx},{cy}) on {el['text'][:40]!r}"

    def tap(self, x, y):
        return self.shell(f"input tap {int(x)} {int(y)}")

    def swipe(self, x1, y1, x2, y2, duration=300):
        return self.shell(f"input swipe {int(x1)} {int(y1)} "
                          f"{int(x2)} {int(y2)} {int(duration)}")

    def type_text(self, text):
        s = str(text).replace(" ", "%s")
        s = "'" + s.replace("'", "'\\''") + "'"
        return self.shell(f"input text {s}")

    def press_key(self, keycode):
        return self.shell(f"input keyevent {keycode}")

    def launch_app(self, package, activity=None):
        if activity:
            return self.shell(f"am start -n {package}/{activity}")
        return self.shell(f"monkey -p {package} -c android.intent.category.LAUNCHER 1")

    def force_stop(self, package):
        return self.shell(f"am force-stop {package}")

    def open_url(self, url):
        url_q = "'" + url.replace("'", "'\\''") + "'"
        return self.shell(f"am start -a android.intent.action.VIEW -d {url_q}")

    def screen_size(self):
        ok, out = self.shell("wm size")
        m = re.search(r"(\d+)x(\d+)", out or "")
        return (int(m.group(1)), int(m.group(2))) if m else (1080, 2400)

    def list_packages(self):
        ok, out = self.shell("pm list packages")
        if not ok: return []
        return [l.replace("package:", "").strip()
                for l in out.splitlines() if l.startswith("package:")]

    def pair_wireless(self, pair_port, code):
        try:
            r = subprocess.run(["adb", "pair", f"localhost:{int(pair_port)}"],
                                input=f"{code}\n", capture_output=True,
                                text=True, timeout=30)
            return r.returncode == 0, (r.stdout + r.stderr).strip()
        except Exception as e:
            return False, str(e)

    def connect_wireless(self, connect_port=5555):
        try:
            r = subprocess.run(["adb", "connect", f"localhost:{int(connect_port)}"],
                                capture_output=True, text=True, timeout=15)
            self._has_adb()
            return r.returncode == 0, (r.stdout + r.stderr).strip()
        except Exception as e:
            return False, str(e)

    def __repr__(self):
        return f"<AndroidDevice mode={self.mode} serial={self.serial!r} " \
               f"model={self.device_info.get('model','?')!r}>"

# ============================================================================
# CORE INFRASTRUCTURE
# ============================================================================
class AuditLog:
    _lock = threading.Lock()

    @classmethod
    def write(cls, kind, action, args, ok, note=""):
        try:
            with cls._lock:
                line = json.dumps({
                    "ts": datetime.now().isoformat(timespec="seconds"),
                    "kind": kind, "action": action,
                    "args": redact(json.dumps(args, default=str))[:2000],
                    "ok": bool(ok), "note": redact(note)[:500],
                })
                os.makedirs(os.path.dirname(AUDIT_FILE), exist_ok=True)
                with open(AUDIT_FILE, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
        except Exception as e:
            logging.warning(f"audit write failed: {e}")

class TaskCancelled(Exception):
    pass

class CancelToken:
    def __init__(self):
        self._flag = threading.Event()
        self._procs = []
        self._lock = threading.Lock()

    def cancel(self):
        self._flag.set()
        with self._lock:
            for p in list(self._procs):
                try:
                    if p.poll() is None:
                        try: os.killpg(os.getpgid(p.pid), signal.SIGTERM)
                        except Exception: p.terminate()
                except Exception: pass

    def reset(self):
        self._flag.clear()
        with self._lock: self._procs = []

    def is_cancelled(self): return self._flag.is_set()

    def check(self):
        if self._flag.is_set(): raise TaskCancelled()

    def register(self, proc):
        with self._lock: self._procs.append(proc)

    def unregister(self, proc):
        with self._lock:
            try: self._procs.remove(proc)
            except ValueError: pass

class PerfMonitor:
    def __init__(self, window=200):
        self.window = window
        self.actions = OrderedDict()
        self.llm_calls = 0; self.llm_ms = 0.0
        self.llm_tokens_in = 0; self.llm_tokens_out = 0
        self.lock = threading.Lock()

    def record_action(self, name, ms, ok):
        with self.lock:
            dq = self.actions.setdefault(name, [])
            dq.append((time.time(), ms, ok))
            if len(dq) > self.window:
                del dq[:len(dq) - self.window]

    def record_llm(self, ms, tin=0, tout=0):
        with self.lock:
            self.llm_calls += 1
            self.llm_ms += ms
            self.llm_tokens_in += int(tin or 0)
            self.llm_tokens_out += int(tout or 0)

    def summary(self):
        with self.lock:
            rows = []
            for name, dq in self.actions.items():
                if not dq: continue
                total = len(dq)
                ok = sum(1 for _, _, o in dq if o)
                avg = sum(ms for _, ms, _ in dq) / total
                rows.append((name, ok / total, avg, total))
            return {
                "actions": rows, "llm_calls": self.llm_calls,
                "llm_avg_ms": (self.llm_ms / self.llm_calls) if self.llm_calls else 0,
                "tokens_in": self.llm_tokens_in,
                "tokens_out": self.llm_tokens_out,
            }

CAPABILITIES = {
    "read_file": "read", "list_dir": "read", "search_files": "read",
    "list_procs": "read", "read_screen": "read", "ui_dump": "read",
    "find_element": "read", "wait_for_element": "read",
    "clipboard_get": "read", "battery_status": "read", "wifi_status": "read",
    "network_info": "read", "device_info": "read", "list_apps": "read",
    "brightness_get": "read", "volume_get": "read", "screen_size": "read",
    "screenshot": "read", "see_screen": "read", "view_image": "read",
    "assert_file": "read", "wait": "read", "check_port": "read",
    "task_complete": "read", "ask_user": "read",
    "write_file": "write", "patch_file": "write",
    "clipboard_set": "write", "notify": "write", "toast": "write",
    "tts_speak": "write", "vibrate": "write",
    "brightness_set": "write", "volume_set": "write",
    "send_sms": "write", "send_email": "write", "send_whatsapp": "write",
    "share_text": "write", "call_number": "write",
    "camera_photo": "write", "write_plugin": "write",
    "reload_plugins": "write",
    "shell": "exec", "assert_cmd": "exec",
    "tap": "desktop", "swipe": "desktop", "long_press": "desktop",
    "type_text": "desktop", "press_key": "desktop",
    "launch_app": "desktop", "open_url": "desktop",
    "home": "desktop", "back": "desktop", "recents": "desktop",
    "wake_screen": "desktop", "lock_screen": "desktop",
    "unlock_screen": "desktop", "click_text": "desktop",
    "click_element": "desktop", "scroll": "desktop", "drag": "desktop",
    "http_request": "net", "web_search": "net", "web_fetch": "net",
    "assert_http": "net",
    "install_app": "privileged", "uninstall_app": "privileged",
    "force_stop": "privileged", "reboot": "privileged",
    "clear_app_data": "privileged", "wifi_toggle": "privileged",
    "data_toggle": "privileged", "airplane_toggle": "privileged",
}

MUTATING_TOOLS = {
    "write_file", "patch_file", "shell", "tap", "swipe", "long_press",
    "type_text", "press_key", "clipboard_set", "send_sms", "send_email",
    "send_whatsapp", "share_text", "call_number", "install_app",
    "uninstall_app", "force_stop", "reboot", "launch_app", "open_url",
    "click_text", "click_element", "drag", "scroll",
    "brightness_set", "volume_set", "clear_app_data",
    "wifi_toggle", "data_toggle", "airplane_toggle",
    "lock_screen", "unlock_screen", "wake_screen",
    "write_plugin", "reload_plugins", "camera_photo",
}

VERIFY_TOOLS = {
    "assert_file", "assert_cmd", "assert_http", "read_screen", "read_file",
    "list_procs", "list_dir", "see_screen", "view_image", "ui_dump",
    "find_element", "battery_status", "wifi_status", "device_info",
    "list_apps", "brightness_get", "volume_get", "screen_size",
}

# ============================================================================
# SESSION / MEMORY / HISTORY
# ============================================================================
class Session:
    def __init__(self, sid, title="", agent="", created=None, updated=None,
                 messages=None):
        self.id = sid
        self.title = title or "New session"
        self.agent = agent or ""
        self.created = created or datetime.now().isoformat(timespec="seconds")
        self.updated = updated or self.created
        self.messages = list(messages or [])

    def to_dict(self):
        return {
            "id": self.id, "title": self.title, "agent": self.agent,
            "created": self.created, "updated": self.updated,
            "messages": self.messages[-80:],
        }

    @classmethod
    def from_dict(cls, d):
        return cls(d.get("id", ""), d.get("title", ""), d.get("agent", ""),
                   d.get("created"), d.get("updated"),
                   d.get("messages") or [])

    def add(self, role, content):
        self.messages.append({
            "role": role, "content": content or "",
            "ts": datetime.now().isoformat(timespec="seconds"),
        })
        if len(self.messages) > 80:
            self.messages = self.messages[-80:]
        self.updated = datetime.now().isoformat(timespec="seconds")

    def preview(self):
        for m in reversed(self.messages):
            if m.get("role") == "user" and (m.get("content") or "").strip():
                return " ".join(str(m["content"]).split())[:48]
        return ""

    def display(self):
        s = self.title
        p = self.preview()
        if p: s += f"  ·  {p}"
        n = len(self.messages)
        if n: s += f"  ({n})"
        return s

class SessionStore:
    def __init__(self, path=SESSIONS_FILE):
        self.path = path
        self.sessions = {}
        self.order = []
        self.current_id = ""
        self.lock = threading.RLock()
        self._load()
        if not self.order:
            self.create(title="Main")

    def _load(self):
        data = None
        if os.path.exists(self.path):
            try: data = json.load(open(self.path, encoding="utf-8"))
            except Exception: data = None
        if not isinstance(data, dict):
            data = {}
        self.current_id = data.get("current") or ""
        for d in (data.get("sessions") or []):
            try:
                ses = Session.from_dict(d)
                if not ses.id: continue
                self.sessions[ses.id] = ses
                self.order.append(ses.id)
            except Exception: pass
        if self.current_id not in self.sessions:
            self.current_id = self.order[0] if self.order else ""

    def save(self):
        with self.lock:
            payload = {
                "current": self.current_id,
                "sessions": [self.sessions[i].to_dict()
                             for i in self.order if i in self.sessions],
            }
            try: atomic_write_json(self.path, payload)
            except Exception as e:
                logging.warning(f"sessions save: {e}")

    def create(self, title="", agent="", activate=True):
        sid = _safe_filename(datetime.now().strftime("s%Y%m%d-%H%M%S-") +
                              uuid.uuid4().hex[:6])
        ses = Session(sid, title or "New session", agent)
        with self.lock:
            self.sessions[sid] = ses
            self.order.append(sid)
            if activate or not self.current_id:
                self.current_id = sid
        self.save()
        return ses

    def get(self, sid): return self.sessions.get(sid)
    def current(self): return self.sessions.get(self.current_id)

    def set_current(self, sid):
        if sid in self.sessions:
            self.current_id = sid; self.save(); return True
        return False

    def rename(self, sid, title):
        ses = self.sessions.get(sid)
        if not ses: return False
        ses.title = (title or "").strip() or "Untitled"
        ses.updated = datetime.now().isoformat(timespec="seconds")
        self.save(); return True

    def delete(self, sid):
        with self.lock:
            if sid not in self.sessions: return False
            self.sessions.pop(sid, None)
            if sid in self.order: self.order.remove(sid)
            if self.current_id == sid:
                self.current_id = self.order[0] if self.order else ""
        if not self.order: self.create(title="Main")
        self.save(); return True

    def list(self):
        return [self.sessions[i] for i in self.order if i in self.sessions]

    def clear(self, sid):
        ses = self.sessions.get(sid)
        if not ses: return False
        ses.messages = []
        ses.updated = datetime.now().isoformat(timespec="seconds")
        self.save(); return True

class HistoryStore:
    MAX = 300
    def __init__(self, path=HISTORY_FILE):
        self.path = path
        self.entries = []
        self._load()

    def _load(self):
        if os.path.exists(self.path):
            try: self.entries = json.load(open(self.path, encoding="utf-8"))[-self.MAX:]
            except Exception: pass

    def add(self, agent, command, success):
        self.entries.append({
            "agent": agent, "command": command, "success": success,
            "ts": datetime.now().isoformat(timespec="seconds"),
        })
        if len(self.entries) > self.MAX:
            self.entries = self.entries[-self.MAX:]
        try: atomic_write_json(self.path, self.entries)
        except Exception: pass

    def get_recent(self, limit=20):
        return list(reversed(self.entries[-limit:]))

# ============================================================================
# PLUGINS
# ============================================================================
class Plugin:
    name = ""
    description = ""
    schema = {"type": "object", "properties": {}, "required": []}
    capabilities = "read"

    def run(self, args):
        return False, "not implemented"

class _ToolAdapter:
    def __init__(self, obj, meta=None):
        self._obj = obj
        meta = meta or {}
        self.name = meta.get("name") or getattr(obj, "name", "") or ""
        self.description = meta.get("description") or getattr(obj, "description", "")
        self.schema = (meta.get("schema") or meta.get("parameters")
                       or getattr(obj, "schema", None)
                       or {"type": "object", "properties": {}, "required": []})

    def run(self, args):
        fn = getattr(self._obj, "run", None)
        if callable(fn): return fn(args or {})
        fn = getattr(self._obj, "execute", None)
        if callable(fn): return fn(args or {})
        if callable(self._obj): return self._obj(args or {})
        return False, f"plugin '{self.name}' has no run()"

class PluginManager:
    def __init__(self, dirs=None):
        self.dirs = dirs or [PLUGIN_DIR]
        self.by_name = {}
        self.errors = []
        self.load_all()

    def load_all(self):
        self.by_name = {}
        self.errors = []
        for d in self.dirs:
            if not os.path.isdir(d):
                self.errors.append(f"missing dir: {d}"); continue
            for f in sorted(os.listdir(d)):
                if not f.endswith(".py") or f.startswith("_"): continue
                try: self._load(os.path.join(d, f))
                except Exception as e:
                    msg = f"{f}: {type(e).__name__}: {e}"
                    self.errors.append(msg)
                    logging.warning(f"plugin load failed {msg}")

    def _register(self, name, adapter):
        if not name: return
        sanitized = _sanitize_tool_name(name)
        base, i = sanitized, 1
        while sanitized in self.by_name:
            sanitized = f"{base}_{i}"; i += 1
        self.by_name[sanitized] = adapter

    def _load(self, path):
        import importlib.util, inspect
        modname = f"tmex_plugin_{_safe_filename(path)}"
        spec = importlib.util.spec_from_file_location(modname, path)
        if spec is None or spec.loader is None:
            raise ImportError("cannot create spec")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[modname] = mod
        spec.loader.exec_module(mod)
        found = False
        reg = getattr(mod, "register", None)
        if callable(reg):
            for it in (reg() or []):
                if isinstance(it, dict) and it.get("name"):
                    self._register(it["name"], _ToolAdapter(it, it)); found = True
                elif hasattr(it, "name"):
                    self._register(it.name, _ToolAdapter(it)); found = True
        tools = getattr(mod, "TOOLS", None)
        if isinstance(tools, (list, tuple)):
            for t in tools:
                if isinstance(t, dict) and t.get("name"):
                    self._register(t["name"], _ToolAdapter(t, t)); found = True
        for _, obj in inspect.getmembers(mod, inspect.isclass):
            if obj.__module__ != mod.__name__: continue
            if obj is Plugin: continue
            if not (callable(getattr(obj, "run", None))
                    or callable(getattr(obj, "execute", None))):
                continue
            try: inst = obj()
            except Exception: continue
            if hasattr(inst, "name") and inst.name:
                self._register(inst.name, _ToolAdapter(inst)); found = True
        if not found:
            raise ValueError("no plugins found")

    def tool_schemas(self):
        return [{"name": n, "description": a.description,
                 "parameters": a.schema}
                for n, a in self.by_name.items()]

    def call(self, name, args):
        p = self.by_name.get(name)
        if not p: return False, f"plugin '{name}' not registered"
        try:
            res = p.run(args or {})
            if isinstance(res, tuple) and len(res) == 2: return res
            return True, res
        except Exception as e:
            return False, f"{type(e).__name__}: {e}"

# ============================================================================
# SHARED HTTP POOL
# ============================================================================
_HTTP_SESSION = None
_HTTP_LOCK = threading.Lock()

def http_session():
    global _HTTP_SESSION
    if not REQUESTS_AVAILABLE: return None
    if _HTTP_SESSION is None:
        with _HTTP_LOCK:
            if _HTTP_SESSION is None:
                try:
                    s = requests.Session()
                    ad = requests.adapters.HTTPAdapter(
                        pool_connections=10, pool_maxsize=24, max_retries=0)
                    s.mount("https://", ad); s.mount("http://", ad)
                    s.headers.update({"User-Agent": f"TMEX/{VERSION}"})
                    _HTTP_SESSION = s
                except Exception: return None
    return _HTTP_SESSION

def http_post(url, **kw):
    s = http_session()
    return s.post(url, **kw) if s is not None else requests.post(url, **kw)

def http_get(url, **kw):
    s = http_session()
    return s.get(url, **kw) if s is not None else requests.get(url, **kw)

# ============================================================================
# LLM LAYER
# ============================================================================
class LLMError(Exception):
    pass

def _openai_tools(schemas):
    return [{"type": "function", "function": {
        "name": s["name"], "description": s.get("description", ""),
        "parameters": s.get("parameters") or {"type": "object",
                                                "properties": {}, "required": []}}}
        for s in schemas]

def _anthropic_tools(schemas):
    return [{"name": s["name"], "description": s.get("description", ""),
             "input_schema": s.get("parameters") or {"type": "object",
                                                      "properties": {}, "required": []}}
            for s in schemas]

def _gemini_tools(schemas):
    return [{"function_declarations": [
        {"name": s["name"], "description": s.get("description", ""),
         "parameters": s.get("parameters") or {"type": "object",
                                                "properties": {}, "required": []}}
        for s in schemas]}]

def _call_openai(provider, key, model, system_prompt, messages, tools,
                 base_url, cancel_token, perf):
    url = base_url or "https://api.openai.com/v1/chat/completions"
    msgs = list(messages)
    if not any(m.get("role") == "system" for m in msgs):
        msgs.insert(0, {"role": "system", "content": system_prompt or ""})
    body = {"model": model, "messages": msgs}
    if tools:
        body["tools"] = _openai_tools(tools)
        body["tool_choice"] = "auto"
    t0 = time.time()
    try:
        r = http_post(url, headers={"Authorization": f"Bearer {key}",
                                     "Content-Type": "application/json"},
                      json=body, timeout=180)
    except Exception as e:
        raise LLMError(f"Request failed: {e}")
    ms = (time.time() - t0) * 1000
    if r.status_code != 200:
        raise LLMError(f"HTTP {r.status_code}: {r.text[:400]}")
    data = r.json()
    if perf:
        u = data.get("usage", {})
        perf.record_llm(ms, u.get("prompt_tokens", 0), u.get("completion_tokens", 0))
    try:
        msg = data["choices"][0]["message"]
    except (KeyError, IndexError) as e:
        raise LLMError(f"Bad response shape: {e}")
    text = msg.get("content") or ""
    tcs = msg.get("tool_calls") or []
    if tcs:
        calls = []
        for tc in tcs:
            try: args = json.loads(tc["function"].get("arguments") or "{}")
            except Exception: args = {}
            calls.append({"id": tc["id"], "name": tc["function"]["name"],
                          "args": args})
        return {"type": "tool_use", "text": text, "calls": calls}
    return {"type": "text", "text": text}

def _call_anthropic(provider, key, model, system_prompt, messages, tools,
                    cancel_token, perf):
    url = "https://api.anthropic.com/v1/messages"
    body = {"model": model, "max_tokens": 4096,
            "system": system_prompt or "", "messages": messages}
    if tools: body["tools"] = _anthropic_tools(tools)
    t0 = time.time()
    try:
        r = http_post(url, headers={
            "x-api-key": key, "anthropic-version": "2023-06-01",
            "Content-Type": "application/json"}, json=body, timeout=180)
    except Exception as e:
        raise LLMError(f"Request failed: {e}")
    ms = (time.time() - t0) * 1000
    if r.status_code != 200:
        raise LLMError(f"HTTP {r.status_code}: {r.text[:400]}")
    data = r.json()
    if perf:
        u = data.get("usage", {})
        perf.record_llm(ms, u.get("input_tokens", 0), u.get("output_tokens", 0))
    content = data.get("content", [])
    text = ""; calls = []
    for b in content:
        if b.get("type") == "text": text += b.get("text", "")
        elif b.get("type") == "tool_use":
            calls.append({"id": b.get("id"), "name": b.get("name"),
                          "args": b.get("input") or {}})
    if calls:
        return {"type": "tool_use", "text": text, "calls": calls}
    return {"type": "text", "text": text}

def _call_gemini(provider, key, model, system_prompt, messages, tools,
                 cancel_token, perf):
    url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
           f"{model}:generateContent?key={key}")
    body = {"contents": messages}
    if system_prompt:
        body["systemInstruction"] = {"parts": [{"text": system_prompt}]}
    if tools: body["tools"] = _gemini_tools(tools)
    t0 = time.time()
    try:
        r = http_post(url, headers={"Content-Type": "application/json"},
                      json=body, timeout=180)
    except Exception as e:
        raise LLMError(f"Request failed: {e}")
    ms = (time.time() - t0) * 1000
    if r.status_code != 200:
        raise LLMError(f"HTTP {r.status_code}: {r.text[:400]}")
    data = r.json()
    if perf:
        u = data.get("usageMetadata", {})
        perf.record_llm(ms, u.get("promptTokenCount", 0),
                        u.get("candidatesTokenCount", 0))
    cands = data.get("candidates", [])
    if not cands: raise LLMError("No candidates in response")
    parts = cands[0].get("content", {}).get("parts", [])
    text = ""; calls = []
    for p in parts:
        if "text" in p: text += p["text"]
        elif "functionCall" in p:
            fc = p["functionCall"]
            calls.append({"id": f"call_{uuid.uuid4().hex[:8]}",
                          "name": fc.get("name"),
                          "args": fc.get("args") or {}})
    if calls:
        return {"type": "tool_use", "text": text, "calls": calls}
    return {"type": "text", "text": text}

def call_llm_tools(provider, key, model, system_prompt, messages, tools,
                   cancel_token=None, perf=None):
    meta = PROVIDER_META.get(provider)
    if not meta: raise LLMError(f"Unknown provider: {provider}")
    adapter = meta.get("adapter", "openai")
    if adapter == "anthropic":
        return _call_anthropic(provider, key, model, system_prompt, messages,
                               tools, cancel_token, perf)
    if adapter == "gemini":
        return _call_gemini(provider, key, model, system_prompt, messages,
                            tools, cancel_token, perf)
    return _call_openai(provider, key, model, system_prompt, messages, tools,
                        meta.get("base_url", ""), cancel_token, perf)

# ============================================================================
# PROMPTS
# ============================================================================
ANDROID_AGENTIC_PROMPT = """You are TMEX, an advanced AI agent running on an Android device via Termux.
You control the device through the tools available. You are NOT a chatbot — you take actions.

## Core Behavior
- Think step by step. Before each action, consider what you're trying to accomplish.
- Never assume. If you're not sure what's on screen, take a screenshot or ui_dump first.
- Confirm before any destructive action (uninstall, reboot, delete files, send messages).
- If a tool fails, try alternative approaches before giving up.
- If nothing works, ask the user with `ask_user`.

## Device Awareness
- Modes: root (su available) or non-root ADB over localhost.
- Check `device_info` if unsure of the device state.
- Android's UI is hierarchical — use `ui_dump` to see the current screen tree,
  then `click_text` or `click_element` to interact.

## Common Flows
- Open an app: `launch_app("com.whatsapp")` → `screenshot` to confirm.
- Send WhatsApp: `launch_app("com.whatsapp")` → `click_text("<name>")` →
  `type_text("<msg>")` → `press_key("enter")`.
- Send SMS: `send_sms(number, text)` — no UI navigation needed.
- Send email: `send_email(to, subject, body)` — opens mail app; user may need to tap send.
- See screen: `see_screen()` (vision-capable model required).
- Battery: `battery_status()`. Apps: `list_apps()`.
- Find UI element: `ui_dump()` then `click_text("label")`.

## Rules
1. Use read-only tools first (screenshot, ui_dump, device_info, list_apps) when unsure.
2. Prefer `send_sms` over UI navigation — faster and more reliable.
3. For apps without a direct API (WhatsApp, Telegram, Instagram), use UI automation:
   launch → navigate → click → type → press.
4. If screenshot shows popups/dialogs, dismiss them with `press_key("back")` or `press_key("home")`.
5. After every mutating action (tap, type, send), verify with `screenshot` or `ui_dump`.
6. When done, call `task_complete` with a summary.

## Alternatives on failure
- If `click_text` fails: `screenshot` to see what's actually there, or try `click_element(resource_id=...)`.
- If `uiautomator dump` fails (WebViews): use screenshot + vision (`see_screen`).
- If `type_text` fails on special chars: `clipboard_set(text)` then `press_key("ctrl+v")` or use an on-screen keyboard.
- If an app won't open: `force_stop` it first, then `launch_app` again.

## Strict Confirmation
- Never send an SMS, email, or WhatsApp without explicit confirmation.
- Never uninstall apps without confirmation.
- Never reboot without confirmation.
- Never run destructive shell commands (rm -rf, dd, mkfs) without confirmation.

The device info is below — use it to inform your actions.
"""

ANDROID_COMMS_PROMPT = """You are TMEX in Communications mode.
Help the user send SMS, WhatsApp messages, emails, and calls.

Direct tools:
- send_sms(number, message) — sends an SMS (needs termux-api)
- send_whatsapp(message, contact=None) — opens WhatsApp with a message
- send_email(to, subject, body) — opens the mail app with a draft
- call_number(number) — opens the dialer with a number
- share_text(text) — opens the Android share sheet

Always confirm before sending. Never guess a contact's number or address —
if missing, use `ask_user` or `list_contacts` (if available).

For WhatsApp when `contact` is None, the message goes to the share sheet
so the user can pick a contact. When `contact` is given, we launch WhatsApp
and navigate to that chat via UI automation (slower, less reliable).
"""

ANDROID_VISION_PROMPT = """You are TMEX with vision capability. You can see the screen.

Use `see_screen()` to take a screenshot and have it analyzed by a vision model.
Use `view_image(path)` to load any image file.

Prefer `see_screen` when:
- `ui_dump` returns empty or unhelpful output (WebViews, games, custom-rendered UIs)
- You need to understand layout, colors, or visually complex state
- `click_text` fails but you can describe what to click

You can describe what you see, find elements, and plan actions based on it.

Follow the same confirmation and verification rules as the main agent:
confirm before destructive actions, verify with `screenshot` after actions.
"""

# ============================================================================
# TOOL SCHEMAS
# ============================================================================
def _schema(name, desc, props, required=None):
    return {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props,
                           "required": required or []}}

_str = lambda d: {"type": "string", "description": d}
_int = lambda d, default=None: {"type": "integer", "description": d} | ({"default": default} if default is not None else {})
_bool = lambda d, default=False: {"type": "boolean", "description": d, "default": default}

TOOL_SCHEMAS = [
    _schema("shell", "Run a shell command on the Android device (via su or adb).",
            {"command": _str("Command to run"),
             "timeout": _int("Timeout in seconds", 30)}, ["command"]),
    _schema("screenshot", "Take a screenshot and save it to a file. Returns the path.",
            {"path": _str("Optional file path (default: ~/screenshot_TIMESTAMP.png)")}, []),
    _schema("screen_size", "Get the screen size in pixels (W x H).", {}, []),
    _schema("see_screen", "Take a screenshot and send it to the vision model for analysis. "
                          "Requires a vision-capable model (gpt-4o, claude-sonnet, gemini-1.5-pro).",
            {"max_width": _int("Max width for the image before sending", 1024)}, []),
    _schema("view_image", "Load an image file and send it to the vision model.",
            {"path": _str("Path to image file"),
             "max_width": _int("Max width", 1024)}, ["path"]),
    _schema("read_screen", "Extract text from the current screen using uiautomator dump.",
            {}, []),
    _schema("ui_dump", "Return the raw uiautomator XML dump of the current screen.",
            {}, []),
    _schema("find_element", "Find UI elements matching text, resource-id, or class. "
                            "Returns bounds and center coordinates.",
            {"text": _str("Text to match (optional)"),
             "resource_id": _str("Resource ID to match (optional)"),
             "class_name": _str("Class name (optional)"),
             "package": _str("Package name (optional)")}, []),
    _schema("wait_for_element", "Wait for a UI element matching text to appear.",
            {"text": _str("Text to match"),
             "timeout": _int("Timeout in seconds", 15)}, ["text"]),
    _schema("tap", "Tap the screen at (x, y).",
            {"x": _int("X coordinate"), "y": _int("Y coordinate")}, ["x", "y"]),
    _schema("swipe", "Swipe from (x1,y1) to (x2,y2).",
            {"x1": _int("Start X"), "y1": _int("Start Y"),
             "x2": _int("End X"), "y2": _int("End Y"),
             "duration": _int("Duration in ms", 300)}, ["x1", "y1", "x2", "y2"]),
    _schema("long_press", "Long-press at (x, y).",
            {"x": _int("X"), "y": _int("Y")}, ["x", "y"]),
    _schema("scroll", "Scroll up, down, left, or right.",
            {"direction": {"type": "string", "enum": ["up", "down", "left", "right"],
                           "description": "Direction"},
             "amount": _int("Scroll distance in pixels", 600)}, ["direction"]),
    _schema("drag", "Drag slowly from (x1,y1) to (x2,y2).",
            {"x1": _int("Start X"), "y1": _int("Start Y"),
             "x2": _int("End X"), "y2": _int("End Y")}, ["x1", "y1", "x2", "y2"]),
    _schema("type_text", "Type text into the currently focused field.",
            {"text": _str("Text to type")}, ["text"]),
    _schema("press_key", "Press an Android key by name or keycode. "
                         "Names: home, back, recents, enter, del, tab, esc, "
                         "up, down, left, right, volume_up, volume_down, power, wake, sleep. "
                         "Or use a numeric keycode.",
            {"key": {"type": "string", "description": "Key name or numeric keycode"}}, ["key"]),
    _schema("home", "Press the Home button.", {}, []),
    _schema("back", "Press the Back button.", {}, []),
    _schema("recents", "Show the recent apps screen.", {}, []),
    _schema("wake_screen", "Wake the screen.", {}, []),
    _schema("lock_screen", "Lock the screen (turn off).", {}, []),
    _schema("unlock_screen", "Unlock the screen. Provide PIN if needed.",
            {"pin": _str("Optional PIN")}, []),
    _schema("click_text", "Find a UI element by text and tap its center. "
                          "The human-like way to click a button.",
            {"text": _str("Text on the button/label"),
             "index": _int("Which match to click if multiple (0-based)", 0),
             "timeout": _int("Wait up to N seconds for it to appear", 5)}, ["text"]),
    _schema("click_element", "Find a UI element by resource-id or class and tap it.",
            {"resource_id": _str("Resource ID"),
             "class_name": _str("Class name"),
             "index": _int("Match index", 0)}, []),
    _schema("launch_app", "Launch an app by package name (e.g. com.whatsapp).",
            {"package": _str("Package name"),
             "activity": _str("Optional specific activity")}, ["package"]),
    _schema("list_apps", "List installed app packages.", {}, []),
    _schema("force_stop", "Force-stop an app.",
            {"package": _str("Package name")}, ["package"]),
    _schema("install_app", "Install an APK file from a local path.",
            {"path": _str("Path to APK file")}, ["path"]),
    _schema("uninstall_app", "Uninstall an app.",
            {"package": _str("Package name")}, ["package"]),
    _schema("clear_app_data", "Clear an app's data (like clearing cache in Settings).",
            {"package": _str("Package name")}, ["package"]),
    _schema("device_info", "Get device info: model, manufacturer, Android version, battery, storage.",
            {}, []),
    _schema("battery_status", "Get battery level and charging state.", {}, []),
    _schema("wifi_status", "Get Wi-Fi connection status.", {}, []),
    _schema("network_info", "Get network interfaces and IP addresses.", {}, []),
    _schema("list_procs", "List running processes (optional pattern filter).",
            {"pattern": _str("Optional process name pattern")}, []),
    _schema("check_port", "Check if a TCP port is open on a host.",
            {"host": _str("Host (default 127.0.0.1)"),
             "port": _int("Port"), "timeout": _int("Timeout seconds", 3)}, ["port"]),
    _schema("brightness_get", "Get screen brightness (0-255).", {}, []),
    _schema("brightness_set", "Set screen brightness (0-255).",
            {"level": _int("Brightness level 0-255")}, ["level"]),
    _schema("volume_get", "Get media volume.", {}, []),
    _schema("volume_set", "Set media volume.",
            {"level": _int("Volume level")}, ["level"]),
    _schema("wifi_toggle", "Turn Wi-Fi on or off.",
            {"on": _bool("True to enable, False to disable")}, ["on"]),
    _schema("data_toggle", "Turn mobile data on or off.",
            {"on": _bool("True to enable, False to disable")}, ["on"]),
    _schema("airplane_toggle", "Toggle airplane mode.",
            {"on": _bool("True to enable")}, ["on"]),
    _schema("reboot", "Reboot the device. Requires root or ADB.",
            {"mode": {"type": "string", "enum": ["normal", "recovery", "bootloader"],
                      "description": "Reboot mode"}}, []),
    _schema("send_sms", "Send an SMS message. Requires termux-api or root.",
            {"number": _str("Phone number"),
             "message": _str("Message text")}, ["number", "message"]),
    _schema("send_whatsapp", "Open WhatsApp with a message. If contact is set, "
                             "attempts to navigate to that chat via UI automation.",
            {"message": _str("Message text"),
             "contact": _str("Optional contact name")}, ["message"]),
    _schema("send_email", "Open the mail app with a pre-filled draft.",
            {"to": _str("Recipient email"),
             "subject": _str("Subject"),
             "body": _str("Body")}, ["to"]),
    _schema("call_number", "Open the dialer with a phone number.",
            {"number": _str("Phone number")}, ["number"]),
    _schema("share_text", "Share text via the Android share sheet.",
            {"text": _str("Text to share")}, ["text"]),
    _schema("clipboard_get", "Get the current clipboard contents.", {}, []),
    _schema("clipboard_set", "Set the clipboard contents.",
            {"text": _str("Text to set")}, ["text"]),
    _schema("notify", "Show an Android notification.",
            {"title": _str("Notification title"),
             "text": _str("Notification text")}, ["text"]),
    _schema("toast", "Show an Android toast message.",
            {"text": _str("Toast text")}, ["text"]),
    _schema("tts_speak", "Speak text aloud with Android TTS.",
            {"text": _str("Text to speak")}, ["text"]),
    _schema("vibrate", "Vibrate the device.",
            {"duration": _int("Duration in ms", 500)}, []),
    _schema("camera_photo", "Take a photo with the camera. Requires termux-api.",
            {"path": _str("Output path (default: ~/photo_TIMESTAMP.jpg)")}, []),
    _schema("read_file", "Read a file from the device.",
            {"path": _str("File path"),
             "max_chars": _int("Max chars to return", 8000)}, ["path"]),
    _schema("write_file", "Write a file on the device.",
            {"path": _str("File path"),
             "content": _str("File content")}, ["path", "content"]),
    _schema("patch_file", "Replace text in a file.",
            {"path": _str("File path"),
             "old": _str("Text to find"),
             "new": _str("Replacement")}, ["path", "old", "new"]),
    _schema("list_dir", "List a directory's contents.",
            {"path": _str("Directory path (default: ~)")}, []),
    _schema("search_files", "Search for files matching a glob pattern.",
            {"path": _str("Start directory"),
             "pattern": _str("Glob pattern (e.g. *.py)")}, ["path", "pattern"]),
    _schema("http_request", "Make an HTTP request.",
            {"method": _str("GET/POST/PUT/DELETE"),
             "url": _str("URL"),
             "headers": {"type": "object", "description": "Optional headers"},
             "json": {"type": "object", "description": "Optional JSON body"}},
            ["method", "url"]),
    _schema("web_search", "Search the web (uses DuckDuckGo).",
            {"query": _str("Search query"),
             "max_results": _int("Max results", 5)}, ["query"]),
    _schema("web_fetch", "Fetch a URL and extract readable text.",
            {"url": _str("URL"),
             "max_chars": _int("Max chars", 8000)}, ["url"]),
    _schema("open_url", "Open a URL in the browser.",
            {"url": _str("URL")}, ["url"]),
    _schema("assert_http", "Assert an HTTP endpoint returns a given status.",
            {"url": _str("URL"),
             "status": _int("Expected status code", 200)}, ["url"]),
    _schema("write_plugin", "Write a Python plugin into the plugins folder and reload. "
                            "The plugin defines register(agent) or TOOLS or a Plugin subclass.",
            {"name": _str("Plugin name (will be <name>.py)"),
             "content": _str("Python source code")}, ["name", "content"]),
    _schema("reload_plugins", "Reload plugins from the plugins folder.", {}, []),
    _schema("wait", "Wait for N seconds.",
            {"seconds": _int("Seconds to wait", 1)}, ["seconds"]),
    _schema("assert_file", "Check that a file exists (or doesn't).",
            {"path": _str("File path"),
             "exists": _bool("True to require exists, False to require not exists", True),
             "contains": _str("Optional text that must be present")},
            ["path"]),
    _schema("assert_cmd", "Run a command and check its exit code (or output).",
            {"command": _str("Command to run"),
             "expect_exit": _int("Expected exit code", 0),
             "contains": _str("Optional text expected in output")},
            ["command"]),
    _schema("ask_user", "Ask the user a question when you are unsure.",
            {"question": _str("The question to ask")}, ["question"]),
    _schema("task_complete", "Signal that the task is complete. Call this when done.",
            {"summary": _str("Summary of what was accomplished")}, ["summary"]),
]

# ============================================================================
# EVENT BUS + WEB CONFIRM BROKER
# ============================================================================
class EventBus:
    def __init__(self):
        self.events = []
        self.counter = 0
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)

    def publish(self, event):
        with self.cond:
            self.counter += 1
            event["_id"] = self.counter
            self.events.append(event)
            if len(self.events) > 5000:
                self.events = self.events[-2500:]
            self.cond.notify_all()

    def wait_since(self, last_id, timeout=30):
        deadline = time.time() + timeout
        with self.cond:
            while True:
                new = [e for e in self.events if e.get("_id", 0) > last_id]
                if new or time.time() >= deadline:
                    return new, self.counter
                remaining = deadline - time.time()
                if remaining <= 0:
                    return [], self.counter
                self.cond.wait(timeout=remaining)

class WebConfirmBroker:
    def __init__(self, event_bus, auto_yes=False):
        self.event_bus = event_bus
        self.pending = {}
        self.counter = 0
        self.lock = threading.Lock()
        self.auto_yes = auto_yes

    def _new_id(self):
        with self.lock:
            self.counter += 1
            return f"conf_{self.counter}_{uuid.uuid4().hex[:6]}"

    def ask(self, title, message, timeout=180):
        if self.auto_yes: return True
        req_id = self._new_id()
        ev = threading.Event()
        with self.lock:
            self.pending[req_id] = {"event": ev, "value": False}
        self.event_bus.publish({
            "type": "confirm_request", "req_id": req_id,
            "kind": "yesno", "title": title, "message": message,
        })
        ev.wait(timeout=timeout)
        with self.lock:
            r = self.pending.pop(req_id, {})
        return bool(r.get("value", False))

    def ask_input(self, title, message, default="", timeout=300):
        if self.auto_yes: return default or ""
        req_id = self._new_id()
        ev = threading.Event()
        with self.lock:
            self.pending[req_id] = {"event": ev, "value": None}
        self.event_bus.publish({
            "type": "confirm_request", "req_id": req_id,
            "kind": "input", "title": title, "message": message,
            "default": default,
        })
        ev.wait(timeout=timeout)
        with self.lock:
            r = self.pending.pop(req_id, {})
        v = r.get("value")
        return v if v is not None else ""

    def ask_choice(self, title, message, options, timeout=600):
        if self.auto_yes: return options[0] if options else None
        req_id = self._new_id()
        ev = threading.Event()
        with self.lock:
            self.pending[req_id] = {"event": ev, "value": None}
        self.event_bus.publish({
            "type": "confirm_request", "req_id": req_id,
            "kind": "choice", "title": title, "message": message,
            "options": options,
        })
        ev.wait(timeout=timeout)
        with self.lock:
            r = self.pending.pop(req_id, {})
        v = r.get("value")
        return v if v is not None else (options[-1] if options else None)

    def answer(self, req_id, value):
        with self.lock:
            p = self.pending.get(req_id)
            if p:
                p["value"] = value
                p["event"].set()
                return True
        return False

# ============================================================================
# AGENT MANAGER (the brain)
# ============================================================================
DESTRUCTIVE_RE = re.compile(
    r"\b(rm\s+-rf|pkill|kill\s+-9|shutdown|reboot|poweroff|"
    r"pm\s+uninstall|pm\s+clear|pm\s+install|"
    r"dd\s+if|mkfs|chmod\s+777|chown|mv\s+/|"
    r"settings\s+put\s+secure|svc\s+wifi\s+disable|svc\s+data\s+disable)\b", re.I)

PERMANENT_ERR = re.compile(
    r"(command not found|No such file or directory|not installed|"
    r"Permission denied|Invalid|unknown option|not recognized|"
    r"uiautomator.*fail|adb.*not.*found|device unauthorized|"
    r"device not found|no devices/emulators)", re.I)

KEYCODE_MAP = {
    "home": 3, "back": 4, "call": 5, "end_call": 6,
    "dpad_up": 19, "up": 19, "dpad_down": 20, "down": 20,
    "dpad_left": 21, "left": 21, "dpad_right": 22, "right": 22,
    "dpad_center": 23, "volume_up": 24, "volume_down": 25,
    "power": 26, "camera": 27, "clear": 28, "tab": 61,
    "space": 62, "enter": 66, "del": 67, "esc": 111,
    "delete": 112, "forward_del": 112, "menu": 82,
    "notification": 83, "search": 84, "media_play": 85,
    "media_stop": 86, "media_next": 87, "media_prev": 88,
    "app_switch": 187, "recents": 187,
    "wakeup": 224, "wake": 224, "sleep": 223,
}

class AgentManager:
    def __init__(self, device, confirm, event_bus, perf=None, plugin_mgr=None):
        self.device = device
        self.confirm = confirm
        self.event_bus = event_bus
        self.perf = perf or PerfMonitor()
        self.plugin_mgr = plugin_mgr or PluginManager()
        self.agents = {}
        self.settings = {}
        self.sessions = SessionStore()
        self.history = HistoryStore()
        self.cancel = None
        self.fingerprints = {}
        self._load()

    def _load(self):
        if os.path.exists(SETTINGS_FILE):
            try: self.settings = json.load(open(SETTINGS_FILE))
            except Exception: self.settings = {}
        for k, v in [("auto_env", True), ("keys", {}), ("auto_confirm", False),
                     ("max_retries", 2), ("supervisor_enabled", True),
                     ("dry_run", False), ("strict_mode", True),
                     ("max_rounds", 40), ("long_term_max_rounds", 200),
                     ("long_term_watchdog_seconds", 3600)]:
            self.settings.setdefault(k, v)
        if os.path.exists(CONFIG_FILE):
            try: self.agents = json.load(open(CONFIG_FILE))
            except Exception: self.agents = {}
        if not self.agents:
            self.agents = self._preset_agents()
            self.save_agents()
        else:
            added = False
            for k, v in self._preset_agents().items():
                if k not in self.agents:
                    self.agents[k] = v; added = True
            if added: self.save_agents()

    @staticmethod
    def _preset_agents():
        return {
            "Android Auto-Pilot": {
                "type": "agentic", "provider": "openai",
                "model": "gpt-4o-mini",
                "system_prompt": ANDROID_AGENTIC_PROMPT,
                "command": "",
                "description": "Full Android agentic mode — controls the device",
            },
            "Android Vision": {
                "type": "agentic", "provider": "openai",
                "model": "gpt-4o",
                "system_prompt": ANDROID_VISION_PROMPT,
                "command": "",
                "description": "Android agent that can see the screen",
            },
            "Communications": {
                "type": "agentic", "provider": "openai",
                "model": "gpt-4o-mini",
                "system_prompt": ANDROID_COMMS_PROMPT,
                "command": "",
                "description": "Send SMS, WhatsApp, emails, make calls",
            },
            "Shell": {
                "type": "shell", "command": "{input}",
                "description": "Run a shell command (via su or adb)",
            },
            "Device Info": {
                "type": "shell",
                "command": "getprop ro.product.model && getprop ro.build.version.release",
                "description": "Get device model and Android version",
            },
            "Screenshot": {
                "type": "shell",
                "command": "screencap -p /sdcard/screenshot.png && echo saved",
                "description": "Take a screenshot to /sdcard/screenshot.png",
            },
            "Python": {
                "type": "python",
                "command": "result = f'Hello {name}, you said: {input}'\nprint(result)",
                "description": "Python agent (sets `result`)",
            },
            "GPT-4o mini": {
                "type": "llm", "provider": "openai", "model": "gpt-4o-mini",
                "system_prompt": "You are a helpful Android assistant.",
                "command": "", "description": "OpenAI GPT-4o mini",
            },
            "Claude": {
                "type": "llm", "provider": "anthropic",
                "model": "claude-sonnet-4-5",
                "system_prompt": "You are a helpful Android assistant.",
                "command": "", "description": "Anthropic Claude",
            },
        }

    def save_agents(self):
        atomic_write_json(CONFIG_FILE, self.agents)

    def save_settings(self):
        atomic_write_json(SETTINGS_FILE, self.settings, mode=0o600)

    def resolve_key(self, provider):
        if self.settings.get("auto_env", True):
            env = PROVIDER_META.get(provider, {}).get("key_env")
            if env and os.getenv(env): return os.getenv(env)
        return self.settings.get("keys", {}).get(provider, "")

    def get_agent_names(self): return sorted(self.agents.keys())
    def get_agent(self, name): return self.agents.get(name, {})

    def _ui(self, kind, payload):
        self.event_bus.publish({"type": "agent_event",
                                 "kind": kind, "payload": payload})

    def cancel_current(self):
        if self.cancel: self.cancel.cancel()

    def run_agent(self, name, user_input, callback, long_term=False,
                  skip_fingerprint=False):
        agent = self.agents.get(name)
        if not agent:
            callback(f"Agent '{name}' not found.")
            return
        fp = (name, (user_input or "").strip().lower())
        if not skip_fingerprint:
            last = self.fingerprints.get(fp)
            if last and time.time() - last < 6:
                callback("⊘ Same request just completed — skipping duplicate.")
                return
        cancel = CancelToken()
        self.cancel = cancel
        self.event_bus.publish({"type": "run_start",
                                 "run_id": uuid.uuid4().hex[:8]})

        def task():
            out = ""; success = False
            try:
                atype = agent.get("type", "shell")
                if atype == "llm":
                    out = self._exec_llm(agent, name, user_input, cancel)
                    success = not out.startswith(("⚠", "✕"))
                elif atype == "agentic":
                    out, success = self._exec_agentic(agent, name, user_input,
                                                       cancel, long_term=long_term)
                elif atype == "python":
                    out = self._exec_python(agent, name, user_input, cancel)
                    success = not out.startswith(("✕", "(cancelled"))
                elif atype in ("shell",):
                    out = self._exec_shell(agent, name, user_input, cancel)
                    success = not out.startswith(("✕", "(cancelled"))
                else:
                    out = f"Unknown agent type: {atype}"
            except TaskCancelled:
                out = "✕ Stopped by user."; success = False
            except Exception as e:
                out = f"{type(e).__name__}: {e}"; success = False
            finally:
                try:
                    if success:
                        self.fingerprints[fp] = time.time()
                        cutoff = time.time() - 60
                        self.fingerprints = {k: v for k, v in self.fingerprints.items()
                                             if v > cutoff}
                    self.history.add(name, user_input, success)
                except Exception as e:
                    logging.warning(f"post-run bookkeeping: {e}")
                self.cancel = None
                try:
                    self.event_bus.publish({"type": "run_end", "success": success})
                except Exception as e:
                    logging.warning(f"run_end publish: {e}")
                try:
                    callback(out)
                except Exception as e:
                    logging.warning(f"callback: {e}")

        threading.Thread(target=task, daemon=True).start()

    def _exec_llm(self, agent, name, user_input, cancel=None):
        provider = agent.get("provider", "")
        key = self.resolve_key(provider)
        if not key:
            return (f"⚠ No API key for '{provider}'. "
                    f"Open Settings → API Keys or export "
                    f"{PROVIDER_META.get(provider, {}).get('key_env', '')}.")
        ses = self.sessions.current()
        history = []
        if ses:
            history = [m for m in ses.messages[-20:]
                       if m.get("role") in ("user", "assistant")]
        adapter = PROVIDER_META.get(provider, {}).get("adapter", "openai")
        try:
            if adapter == "anthropic":
                msgs = [{"role": m["role"], "content": m["content"]} for m in history]
                msgs.append({"role": "user", "content": user_input})
                res = call_llm_tools(provider, key, agent.get("model", ""),
                                     agent.get("system_prompt", ""), msgs, [],
                                     cancel_token=cancel, perf=self.perf)
            elif adapter == "gemini":
                msgs = [{"role": "model" if m["role"] == "assistant" else "user",
                         "parts": [{"text": m["content"]}]} for m in history]
                msgs.append({"role": "user", "parts": [{"text": user_input}]})
                res = call_llm_tools(provider, key, agent.get("model", ""),
                                     agent.get("system_prompt", ""), msgs, [],
                                     cancel_token=cancel, perf=self.perf)
            else:
                msgs = [{"role": "system", "content": agent.get("system_prompt", "")}]
                for m in history:
                    msgs.append({"role": m["role"], "content": m["content"]})
                msgs.append({"role": "user", "content": user_input})
                res = call_llm_tools(provider, key, agent.get("model", ""),
                                     agent.get("system_prompt", ""), msgs, [],
                                     cancel_token=cancel, perf=self.perf)
        except LLMError as e:
            return f"⚠ {e}"
        text = res.get("text") or ""
        self._record_session(name, user_input, text)
        return text or "(empty response)"

    def _exec_shell(self, agent, name, user_input, cancel=None):
        template = agent.get("command", "")
        if not template.strip():
            return "(empty command)"
        cmd = template.replace("{name}", shlex_quote(name)) \
                      .replace("{input}", shlex_quote(user_input))
        needs_confirm = (self.device.mode != "none"
                         and not self.confirm.auto_yes
                         and not self.settings.get("auto_confirm", False))
        if DESTRUCTIVE_RE.search(cmd): needs_confirm = True
        if needs_confirm:
            preview = cmd[:400]
            if not self.confirm.ask("Confirm execution",
                                     f"About to run:\n\n{preview}\n\nProceed?"):
                AuditLog.write("exec", "shell", {"cmd": cmd[:300]}, False,
                               "user denied")
                return "(cancelled by user)"
        ok, out = self.device.shell(cmd, timeout=120)
        AuditLog.write("exec", "shell", {"cmd": cmd[:300]}, ok, out[:200])
        if not ok:
            body = out.rstrip() if out.strip() else "(no output)"
            return f"✕ shell failed:\n{body}"
        return out.rstrip() if out.strip() else "(exit 0, no output)"

    def _exec_python(self, agent, name, user_input, cancel=None):
        code = agent.get("command", "")
        if isinstance(code, list): code = "\n".join(str(c) for c in code)
        if not str(code).strip(): return "(empty python code)"
        indented = "\n".join("    " + l for l in str(code).splitlines()) or "    pass"
        wrapper = ("import sys\n"
                   f"input = {user_input!r}\n"
                   f"name = {name!r}\n"
                   "result = None\n"
                   "try:\n" + indented + "\n"
                   "except SystemExit: raise\n"
                   "except Exception:\n"
                   "    import traceback; traceback.print_exc()\n"
                   "    sys.exit(1)\n"
                   "if result is not None: print(result)\n")
        tmp = os.path.join(tempfile.gettempdir(),
                            f"agent_py_{uuid.uuid4().hex[:8]}.py")
        try:
            with open(tmp, "w", encoding="utf-8") as f: f.write(wrapper)
            r = subprocess.run(["python3", "-I", tmp], capture_output=True,
                               text=True, timeout=120)
            out = (r.stdout or "") + (r.stderr or "")
            if r.returncode != 0:
                return f"✕ python failed:\n{out.rstrip() or '(no output)'}"
            return out.rstrip() if out.strip() else "(exit 0, no output)"
        except Exception as e:
            return f"✕ {type(e).__name__}: {e}"
        finally:
            try: os.remove(tmp)
            except Exception: pass

    def _all_tools(self):
        return TOOL_SCHEMAS + self.plugin_mgr.tool_schemas()

    def _resolve_max_rounds(self, agent, long_term):
        try:
            if long_term:
                mr = int(agent.get("long_term_max_rounds")
                         or self.settings.get("long_term_max_rounds", 200))
                return max(mr, 10)
            mr = int(agent.get("max_rounds")
                     or self.settings.get("max_rounds", 40))
            return max(mr, 5)
        except Exception:
            return 200 if long_term else 40

    def _compact_context(self, messages, adapter, max_chars=120_000):
        total = sum(len(json.dumps(m, default=str)) for m in messages)
        if total <= max_chars: return messages
        try:
            for m in messages[:-8]:
                if adapter == "openai" and m.get("role") == "tool":
                    if len(str(m.get("content", ""))) > 600:
                        m["content"] = str(m["content"])[:600] + "…[compacted]…"
                elif adapter == "anthropic" and isinstance(m.get("content"), list):
                    for b in m["content"]:
                        if b.get("type") == "tool_result" and \
                                len(str(b.get("content", ""))) > 600:
                            b["content"] = str(b["content"])[:600] + "…"
                elif adapter == "gemini" and isinstance(m.get("parts"), list):
                    for p in m["parts"]:
                        fr = p.get("functionResponse")
                        if isinstance(fr, dict):
                            r = fr.get("response")
                            if isinstance(r, dict) and "result" in r and \
                                    len(str(r["result"])) > 600:
                                r["result"] = str(r["result"])[:600] + "…"
        except Exception: pass
        return messages

    def _exec_agentic(self, agent, name, user_input, cancel, long_term=False):
        provider = agent.get("provider", "")
        model = agent.get("model", "")
        key = self.resolve_key(provider)
        if not key:
            return (f"Agentic mode requires an API key for '{provider}'."), False
        adapter = PROVIDER_META.get(provider, {}).get("adapter", "openai")
        tools = self._all_tools()
        vision_ok = _model_supports_vision(provider, model)
        if not vision_ok:
            tools = [t for t in tools
                     if t["name"] not in ("see_screen", "view_image")]
        max_rounds = self._resolve_max_rounds(agent, long_term)

        env_info = {
            "device": self.device.device_info,
            "mode": self.device.mode,
            "screen": list(self.device.screen_size()) if self.device.mode != "none" else None,
            "termux": is_termux(),
            "tools_available": len(tools),
            "vision": vision_ok,
        }
        system = (agent.get("system_prompt") or ANDROID_AGENTIC_PROMPT) + \
                 "\n\nEnvironment:\n" + json.dumps(env_info, indent=2)
        if long_term:
            system += (f"\n\nLong-term mode: {max_rounds} round budget. "
                       f"Take your time, verify thoroughly, and call "
                       f"task_complete when truly done.")

        ses = self.sessions.current()
        history = []
        if ses:
            history = [m for m in ses.messages[-30:]
                       if m.get("role") in ("user", "assistant")]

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
            return (f"🧪 DRY RUN — plan shown, no execution.\n"
                    f"Agent: {name}\nModel: {provider}/{model}\n"
                    f"Mode: {self.device.mode} · Tools: {len(tools)} · "
                    f"Vision: {vision_ok}\nRound budget: {max_rounds}"
                    + (" (long-term)" if long_term else "")), True

        results = []
        completed = set()
        fail_streak = {}
        pending_mutations = 0
        supervisor_rounds = 0
        last_text = ""
        ctx = {"provider": provider, "model": model}

        for round_ in range(max_rounds):
            if cancel.is_cancelled(): raise TaskCancelled()
            messages = self._compact_context(messages, adapter)

            if max_rounds > 15 and round_ in (max_rounds - 10, max_rounds - 5):
                nudge = (f"Round {round_+1}/{max_rounds}. Wrap up soon: "
                         f"call task_complete with what you have, or ask_user.")
                if adapter == "anthropic" and messages and \
                        messages[-1].get("role") == "user" and \
                        isinstance(messages[-1].get("content"), list):
                    messages[-1]["content"].append({"type": "text", "text": nudge})
                elif adapter == "gemini" and messages and \
                        messages[-1].get("role") == "user" and \
                        isinstance(messages[-1].get("parts"), list):
                    messages[-1]["parts"].append({"text": nudge})
                else:
                    messages.append({"role": "user", "content": nudge})

            self._ui("phase", f"Thinking (round {round_+1}/{max_rounds})…")
            try:
                resp = call_llm_tools(provider, key, model, system, messages,
                                       tools, cancel_token=cancel, perf=self.perf)
            except LLMError as e:
                return f"✕ LLM error: {e}", False

            text = resp.get("text")
            if text:
                last_text = text
                self._ui("stream", text)

            if resp["type"] == "text":
                summary = text or "(model returned no text)"
                self._record_session(name, user_input, summary)
                return summary, True

            if adapter == "openai":
                messages.append({
                    "role": "assistant", "content": text or "",
                    "tool_calls": [{"id": c["id"], "type": "function",
                                    "function": {"name": c["name"],
                                                 "arguments": json.dumps(c["args"])}}
                                   for c in resp["calls"]],
                })
            elif adapter == "anthropic":
                ac = []
                if text: ac.append({"type": "text", "text": text})
                for c in resp["calls"]:
                    ac.append({"type": "tool_use", "id": c["id"],
                               "name": c["name"], "input": c["args"]})
                messages.append({"role": "assistant", "content": ac})
            elif adapter == "gemini":
                parts = []
                if text: parts.append({"text": text})
                for c in resp["calls"]:
                    parts.append({"functionCall": {"name": c["name"],
                                                    "args": c["args"]}})
                messages.append({"role": "model", "parts": parts})

            pending_vision = []

            for call in resp["calls"]:
                cname = call["name"]; cargs = call["args"]
                self._ui("step", (round_ + 1, max_rounds,
                                   f"{cname}({self._compact_args(cargs)})",
                                   "running"))

                if cname == "task_complete":
                    if self.settings.get("supervisor_enabled") and \
                            pending_mutations > 0 and supervisor_rounds < 1:
                        supervisor_rounds += 1
                        self._append_tool_result(
                            messages, adapter, call,
                            f"Supervisor: {pending_mutations} mutating actions "
                            f"executed without verification. Verify final state "
                            f"with assert_file, assert_cmd, read_screen, "
                            f"or screenshot. Then call task_complete again.")
                        continue
                    summary = cargs.get("summary", text or "Task complete.")
                    self._record_session(name, user_input, summary)
                    return summary, True

                if cname == "ask_user":
                    q = cargs.get("question", "Please clarify.")
                    ans = self.confirm.ask_input("Agent needs input", q) or ""
                    self._append_tool_result(messages, adapter, call,
                                              f"User replied: {ans}")
                    continue

                sig = (cname, json.dumps(cargs, sort_keys=True))
                if sig in completed:
                    self._append_tool_result(messages, adapter, call,
                        "Already completed earlier — avoid repeating.")
                    continue

                ok, out = self._dispatch_tool(call, cancel, context=ctx)

                if ok and isinstance(out, dict) and "_vision" in out:
                    v = out["_vision"]
                    results.append((cname, True, v.get("summary", "image")[:200]))
                    self._ui("step", (round_ + 1, max_rounds, cname, "ok"))
                    if adapter == "openai":
                        messages.append({"role": "tool", "tool_call_id": call["id"],
                                         "content": v.get("summary", "Image captured")})
                        pending_vision.append(v)
                    else:
                        self._append_tool_result(messages, adapter, call, out)
                    if cname in VERIFY_TOOLS and pending_mutations > 0:
                        pending_mutations = 0
                    continue

                results.append((cname, ok, str(out)[:500]))
                self._ui("step", (round_ + 1, max_rounds, cname,
                                   "ok" if ok else "fail"))

                if ok:
                    fail_streak.pop(cname, None)
                else:
                    entry = fail_streak.setdefault(cname, {"count": 0, "last": None})
                    sig_s = json.dumps(cargs, sort_keys=True)
                    if entry["last"] != sig_s:
                        entry["count"] += 1; entry["last"] = sig_s
                    if entry["count"] >= 3:
                        fail_streak.pop(cname, None)
                        completed.add(sig)
                        self._append_tool_result(messages, adapter, call,
                            f"⚠ CIRCUIT BREAKER: '{cname}' failed "
                            f"{entry['count']} times. You MUST change strategy: "
                            f"try a different tool or call ask_user.")
                        continue

                if not ok and PERMANENT_ERR.search(str(out)):
                    options = (["Retry", "Cancel"] if self.settings.get("strict_mode")
                               else ["Retry", "Skip", "Cancel"])
                    choice = self.confirm.ask_choice(
                        f"Step failed: {cname}",
                        f"{cname} failed:\n{str(out)[:600]}", options)
                    if choice == "Retry":
                        ok, out = self._dispatch_tool(call, cancel, context=ctx)
                        results.append((cname, ok, str(out)[:500]))
                    elif choice == "Cancel":
                        raise TaskCancelled()
                    else:
                        self._append_tool_result(messages, adapter, call,
                                                  f"[SKIPPED] {out}")
                        continue

                if ok:
                    completed.add(sig)
                    if cname in MUTATING_TOOLS: pending_mutations += 1
                    if cname in VERIFY_TOOLS and pending_mutations > 0:
                        pending_mutations = 0

                tool_result = out if ok else f"ERROR: {out}"
                self._append_tool_result(messages, adapter, call, tool_result)

            if pending_vision and adapter == "openai":
                content = [{"type": "text", "text": "Images from tool result:"}]
                for v in pending_vision:
                    content.append({"type": "image_url", "image_url": {
                        "url": f"data:{v['mime']};base64,{v['b64']}"}})
                messages.append({"role": "user", "content": content})

        if last_text.strip():
            summary = (last_text.strip() +
                       f"\n\n_Stopped at max rounds ({max_rounds}) — partial._")
            self._record_session(name, user_input, summary)
            return summary, True
        return f"✕ Reached max rounds ({max_rounds}) without task_complete.", False

    @staticmethod
    def _compact_args(args):
        try:
            s = json.dumps(args, default=str)
            return s if len(s) < 80 else s[:77] + "…"
        except Exception:
            return str(args)[:80]

    def _append_tool_result(self, messages, adapter, call, result):
        if isinstance(result, dict) and "_vision" in result:
            v = result["_vision"]
            b64 = v.get("b64", ""); mime = v.get("mime", "image/png")
            summary = v.get("summary", "image")
            if adapter == "anthropic":
                messages.append({"role": "user", "content": [{
                    "type": "tool_result", "tool_use_id": call["id"],
                    "content": [{"type": "text", "text": summary},
                                {"type": "image", "source": {
                                    "type": "base64", "media_type": mime,
                                    "data": b64}}]}]})
                return
            if adapter == "gemini":
                messages.append({"role": "user", "parts": [
                    {"functionResponse": {"name": call["name"],
                                          "response": {"result": summary}}},
                    {"inlineData": {"mimeType": mime, "data": b64}}]})
                return
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "content": summary})
            messages.append({"role": "user", "content": [
                {"type": "text", "text": "Image attached:"},
                {"type": "image_url", "image_url": {
                    "url": f"data:{mime};base64,{b64}"}}]})
            return
        if adapter == "openai":
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "content": str(result)[:8000]})
        elif adapter == "anthropic":
            messages.append({"role": "user", "content": [{
                "type": "tool_result", "tool_use_id": call["id"],
                "content": str(result)[:8000]}]})
        elif adapter == "gemini":
            messages.append({"role": "user", "parts": [{
                "functionResponse": {"name": call["name"],
                                     "response": {"result": str(result)[:8000]}}}]})

    def _record_session(self, agent_name, user_input, reply):
        try:
            ses = self.sessions.current()
            if not ses: return
            ses.add("user", user_input)
            ses.add("assistant", reply)
            if not ses.agent: ses.agent = agent_name
            if ses.title in ("", "New session", "Main"):
                t = " ".join(str(user_input).split())[:40]
                if t: ses.title = t
            self.sessions.save()
        except Exception as e:
            logging.warning(f"session record: {e}")

    def _dispatch_tool(self, call, cancel, context=None):
        name = call["name"]; args = call.get("args") or {}
        cap = CAPABILITIES.get(name, "write")
        if cap in ("exec", "privileged", "write") and \
                not self.confirm.auto_yes and \
                not self.settings.get("auto_confirm", False):
            if cap == "privileged" or (cap == "exec" and name != "shell"):
                preview = json.dumps(args, default=str)[:600]
                if not self.confirm.ask(f"Allow {cap}?",
                                        f"{name}\n{preview}"):
                    AuditLog.write(cap, name, args, False, "denied")
                    return False, "denied by capability policy"
        t0 = time.time()
        try:
            if name in self.plugin_mgr.by_name:
                ok, out = self.plugin_mgr.call(name, args)
            else:
                ok, out = self._dispatch_core(name, args, cancel, context=context)
        except TaskCancelled:
            raise
        except Exception as e:
            ok, out = False, f"{type(e).__name__}: {e}"
        finally:
            self.perf.record_action(name, (time.time() - t0) * 1000, ok)
            if cap in ("exec", "privileged"):
                log_out = str(out)
                if isinstance(out, dict) and "_vision" in out:
                    log_out = out["_vision"].get("summary", "(image)")
                AuditLog.write(cap, name, args, ok, log_out[:300])
        return ok, out

    def _dispatch_core(self, name, args, cancel, context=None):
        ctx = context or {}
        d = self.device

        if name == "shell":
            return d.shell(args.get("command", ""),
                           timeout=int(args.get("timeout", 30)))
        if name == "read_file":
            try:
                path = os.path.expanduser(args["path"])
                data = open(path, encoding="utf-8", errors="replace").read()
                mc = int(args.get("max_chars", 8000))
                return True, data[:mc] + ("…" if len(data) > mc else "")
            except Exception as e:
                return False, str(e)
        if name == "write_file":
            try:
                path = os.path.expanduser(args["path"])
                os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(args.get("content", ""))
                return True, f"Wrote {len(args.get('content',''))} chars to {path}"
            except Exception as e:
                return False, str(e)
        if name == "patch_file":
            try:
                path = os.path.expanduser(args["path"])
                s = open(path, encoding="utf-8").read()
                if args["old"] not in s:
                    return False, f"old string not found in {path}"
                s = s.replace(args["old"], args["new"], 1)
                open(path, "w", encoding="utf-8").write(s)
                return True, f"Patched {path}"
            except Exception as e:
                return False, str(e)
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
            except Exception as e:
                return False, str(e)
        if name == "search_files":
            import glob as _glob
            try:
                path = os.path.expanduser(args["path"])
                pattern = args["pattern"]
                matches = _glob.glob(os.path.join(path, "**", pattern),
                                      recursive=True)[:200]
                return True, "\n".join(matches) if matches else "(no matches)"
            except Exception as e:
                return False, str(e)
        if name == "screenshot":
            try:
                path = args.get("path") or os.path.expanduser(
                    f"~/screenshot_{int(time.time())}.png")
                data = d.screenshot_bytes()
                if not data: return False, "Screenshot failed (no root/ADB?)"
                open(path, "wb").write(data)
                return True, f"Screenshot saved: {path} ({len(data)} bytes)"
            except Exception as e:
                return False, str(e)
        if name == "screen_size":
            w, h = d.screen_size()
            return True, f"{w}x{h}"
        if name == "see_screen":
            if not _model_supports_vision(ctx.get("provider", ""),
                                          ctx.get("model", "")):
                return False, (f"Model '{ctx.get('model')}' doesn't support "
                               f"vision. Use gpt-4o, claude-sonnet-4-5, or "
                               f"gemini-1.5-pro.")
            data = d.screenshot_bytes()
            if not data: return False, "Screenshot failed"
            try:
                b64, mime = _encode_image_for_vision(
                    data, int(args.get("max_width", 1024)))
                return True, {"_vision": {"b64": b64, "mime": mime,
                                          "summary": "Screen captured"}}
            except Exception as e:
                return False, str(e)
        if name == "view_image":
            if not _model_supports_vision(ctx.get("provider", ""),
                                          ctx.get("model", "")):
                return False, "Vision not supported by current model"
            path = os.path.expanduser(args.get("path", ""))
            if not os.path.exists(path): return False, f"Not found: {path}"
            try:
                data = open(path, "rb").read()
                b64, mime = _encode_image_for_vision(data,
                    int(args.get("max_width", 1024)))
                return True, {"_vision": {"b64": b64, "mime": mime,
                                          "summary": f"Image: {path}"}}
            except Exception as e:
                return False, str(e)
        if name == "read_screen":
            xml = d.ui_dump()
            if not xml: return False, "ui_dump failed"
            try:
                root = ET.fromstring(xml)
                texts = []
                for n in root.iter("node"):
                    t = n.attrib.get("text", "").strip()
                    if t: texts.append(t)
                return True, "\n".join(texts) or "(no text on screen)"
            except Exception as e:
                return False, str(e)
        if name == "ui_dump":
            xml = d.ui_dump()
            if not xml: return False, "ui_dump failed"
            return True, xml[:8000]
        if name == "find_element":
            matches = d.find_elements(
                text=args.get("text"), resource_id=args.get("resource_id"),
                class_name=args.get("class_name"), package=args.get("package"))
            if not matches:
                return False, "No matches"
            return True, json.dumps([{
                "text": m["text"], "resource_id": m["resource_id"],
                "class": m["class"], "bounds": list(m["bounds"]),
                "center": list(m["center"]), "clickable": m["clickable"],
            } for m in matches[:20]], indent=2)
        if name == "wait_for_element":
            text = args["text"]; timeout = int(args.get("timeout", 15))
            deadline = time.time() + timeout
            while time.time() < deadline:
                matches = d.find_elements(text=text)
                if matches:
                    return True, f"Found: {matches[0]['center']}"
                time.sleep(0.5)
            return False, f"'{text}' not found within {timeout}s"
        if name == "tap":
            return d.tap(args["x"], args["y"])
        if name == "swipe":
            return d.swipe(args["x1"], args["y1"], args["x2"], args["y2"],
                           int(args.get("duration", 300)))
        if name == "long_press":
            return d.swipe(args["x"], args["y"], args["x"], args["y"], 1000)
        if name == "scroll":
            w, h = d.screen_size()
            dirn = args["direction"]; amt = int(args.get("amount", 600))
            cx, cy = w // 2, h // 2
            if dirn == "down": return d.swipe(cx, cy + amt // 2, cx, cy - amt // 2, 400)
            if dirn == "up":   return d.swipe(cx, cy - amt // 2, cx, cy + amt // 2, 400)
            if dirn == "right": return d.swipe(cx + amt // 2, cy, cx - amt // 2, cy, 400)
            if dirn == "left": return d.swipe(cx - amt // 2, cy, cx + amt // 2, cy, 400)
            return False, f"Unknown direction: {dirn}"
        if name == "drag":
            return d.swipe(args["x1"], args["y1"], args["x2"], args["y2"], 1000)
        if name == "type_text":
            return d.type_text(args["text"])
        if name == "press_key":
            k = args["key"]
            if str(k).isdigit():
                code = int(k)
            else:
                code = KEYCODE_MAP.get(str(k).lower(), None)
            if code is None:
                return False, f"Unknown key: {k}"
            return d.press_key(code)
        if name == "home": return d.press_key(3)
        if name == "back": return d.press_key(4)
        if name == "recents": return d.press_key(187)
        if name == "wake_screen": return d.press_key(224)
        if name == "lock_screen": return d.press_key(223)
        if name == "unlock_screen":
            d.press_key(224)
            time.sleep(0.3)
            d.swipe(d.screen_size()[0] // 2,
                    d.screen_size()[1] * 3 // 4,
                    d.screen_size()[0] // 2,
                    d.screen_size()[1] // 4, 300)
            if args.get("pin"):
                time.sleep(0.5)
                d.type_text(str(args["pin"]))
                d.press_key(66)
            return True, "Unlock sequence sent"
        if name == "click_text":
            timeout = int(args.get("timeout", 5))
            deadline = time.time() + timeout
            while time.time() < deadline:
                ok, out = d.click_element(text=args["text"],
                                           index=int(args.get("index", 0)))
                if ok: return True, out
                time.sleep(0.4)
            return False, f"'{args['text']}' not found"
        if name == "click_element":
            return d.click_element(resource_id=args.get("resource_id"),
                                   class_name=args.get("class_name"),
                                   index=int(args.get("index", 0)))
        if name == "launch_app":
            return d.launch_app(args["package"], args.get("activity"))
        if name == "list_apps":
            pkgs = d.list_packages()
            return True, f"{len(pkgs)} packages:\n" + "\n".join(pkgs[:200])
        if name == "force_stop":
            return d.force_stop(args["package"])
        if name == "install_app":
            path = os.path.expanduser(args["path"])
            if not os.path.exists(path): return False, f"Not found: {path}"
            if d.mode == "adb":
                r = subprocess.run(["adb", "-s", d.serial, "install", "-r", path],
                                    capture_output=True, text=True, timeout=120)
                return r.returncode == 0, (r.stdout + r.stderr).strip()
            return d.shell(f"pm install -r {shlex_quote(path)}", timeout=120)
        if name == "uninstall_app":
            pkg = args["package"]
            if d.mode == "adb":
                r = subprocess.run(["adb", "-s", d.serial, "uninstall", pkg],
                                    capture_output=True, text=True, timeout=60)
                return r.returncode == 0, (r.stdout + r.stderr).strip()
            return d.shell(f"pm uninstall {pkg}")
        if name == "clear_app_data":
            return d.shell(f"pm clear {args['package']}")
        if name == "device_info":
            info = dict(d.device_info)
            info["mode"] = d.mode
            ok, bat = d.shell("dumpsys battery | grep level")
            if ok: info["battery"] = bat.strip()
            ok, storage = d.shell("df -h /data | tail -1")
            if ok: info["storage"] = storage.strip()
            return True, json.dumps(info, indent=2)
        if name == "battery_status":
            ok, out = d.shell("dumpsys battery")
            return ok, out[:2000]
        if name == "wifi_status":
            if has_tool("termux-wifi-connectioninfo"):
                r = subprocess.run(["termux-wifi-connectioninfo"],
                                   capture_output=True, text=True, timeout=10)
                return r.returncode == 0, r.stdout[:2000]
            ok, out = d.shell("dumpsys wifi | head -40")
            return ok, out[:2000]
        if name == "network_info":
            ok, out = d.shell("ip addr show")
            return ok, out[:2000]
        if name == "list_procs":
            pat = args.get("pattern", "")
            cmd = f"ps -A | grep {shlex_quote(pat)}" if pat else "ps -A"
            ok, out = d.shell(cmd)
            return ok, out[:4000]
        if name == "check_port":
            host = args.get("host", "127.0.0.1"); port = int(args["port"])
            try:
                s = socket.create_connection((host, port),
                                              timeout=int(args.get("timeout", 3)))
                s.close()
                return True, f"{host}:{port} open"
            except Exception as e:
                return False, f"{host}:{port} closed ({e})"
        if name == "brightness_get":
            ok, out = d.shell("settings get system screen_brightness")
            return ok, out.strip()
        if name == "brightness_set":
            lvl = max(0, min(255, int(args["level"])))
            return d.shell(f"settings put system screen_brightness {lvl}")
        if name == "volume_get":
            ok, out = d.shell("media volume --get")
            return ok, out[:500]
        if name == "volume_set":
            return d.shell(f"media volume --set {int(args['level'])}")
        if name == "wifi_toggle":
            return d.shell(f"svc wifi {'enable' if args['on'] else 'disable'}")
        if name == "data_toggle":
            return d.shell(f"svc data {'enable' if args['on'] else 'disable'}")
        if name == "airplane_toggle":
            on = 1 if args["on"] else 0
            d.shell(f"settings put global airplane_mode_on {on}")
            d.shell(f"am broadcast -a android.intent.action.AIRPLANE_MODE "
                    f"--ez state {str(bool(args['on'])).lower()}")
            return True, f"Airplane mode {'on' if on else 'off'}"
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
            return False, f"Unknown mode: {mode}"
        if name == "send_sms":
            num = args["number"]; msg = args["message"]
            if has_tool("termux-sms-send"):
                r = subprocess.run(["termux-sms-send", "-n", str(num), str(msg)],
                                   capture_output=True, text=True, timeout=20)
                return r.returncode == 0, (r.stdout + r.stderr).strip()
            url = f"sms:{num}?body={msg}"
            url_q = "'" + url.replace("'", "'\\''") + "'"
            return d.shell(f"am start -a android.intent.action.SENDTO -d {url_q}")
        if name == "send_whatsapp":
            msg = args["message"]; contact = args.get("contact")
            if contact:
                d.launch_app("com.whatsapp")
                time.sleep(2)
                d.press_key(84)
                time.sleep(0.5)
                d.type_text(contact)
                time.sleep(1)
                d.press_key(66)
                time.sleep(1)
                d.type_text(msg)
                return True, f"Opened WhatsApp with '{contact}' — message typed. Press send to deliver."
            msg_q = "'" + msg.replace("'", "'\\''") + "'"
            return d.shell(
                f"am start -a android.intent.action.SEND -t text/plain "
                f"--es android.intent.extra.TEXT {msg_q} "
                f"-p com.whatsapp")
        if name == "send_email":
            to = args["to"]; subj = args.get("subject", ""); body = args.get("body", "")
            url = f"mailto:{to}?subject={subj}&body={body}"
            url_q = "'" + url.replace("'", "'\\''") + "'"
            return d.shell(f"am start -a android.intent.action.SENDTO -d {url_q}")
        if name == "call_number":
            url_q = "'" + f"tel:{args['number']}".replace("'", "'\\''") + "'"
            return d.shell(f"am start -a android.intent.action.DIAL -d {url_q}")
        if name == "share_text":
            text_q = "'" + args["text"].replace("'", "'\\''") + "'"
            return d.shell(
                f"am start -a android.intent.action.SEND -t text/plain "
                f"--es android.intent.extra.TEXT {text_q}")
        if name == "clipboard_get":
            if has_tool("termux-clipboard-get"):
                r = subprocess.run(["termux-clipboard-get"], capture_output=True,
                                   text=True, timeout=10)
                return r.returncode == 0, r.stdout
            return False, "termux-api not installed (pkg install termux-api)"
        if name == "clipboard_set":
            if has_tool("termux-clipboard-set"):
                r = subprocess.run(["termux-clipboard-set", args["text"]],
                                   capture_output=True, text=True, timeout=10)
                return r.returncode == 0, "clipboard set"
            return False, "termux-api not installed"
        if name == "notify":
            if has_tool("termux-notification"):
                r = subprocess.run(["termux-notification", "--title",
                                     args.get("title", "TMEX"), "--content",
                                     args["text"]], capture_output=True,
                                    text=True, timeout=10)
                return r.returncode == 0, "notification shown"
            return False, "termux-api not installed"
        if name == "toast":
            if has_tool("termux-toast"):
                r = subprocess.run(["termux-toast", args["text"]],
                                   capture_output=True, text=True, timeout=10)
                return r.returncode == 0, "toast shown"
            return False, "termux-api not installed"
        if name == "tts_speak":
            if has_tool("termux-tts-speak"):
                r = subprocess.run(["termux-tts-speak", args["text"]],
                                   capture_output=True, text=True, timeout=30)
                return r.returncode == 0, "spoken"
            return False, "termux-api not installed"
        if name == "vibrate":
            if has_tool("termux-vibrate"):
                r = subprocess.run(["termux-vibrate", "-d",
                                     str(int(args.get("duration", 500)))],
                                    capture_output=True, text=True, timeout=10)
                return r.returncode == 0, "vibrated"
            return d.shell("input keyevent 0")
        if name == "camera_photo":
            if has_tool("termux-camera-photo"):
                path = args.get("path") or os.path.expanduser(
                    f"~/photo_{int(time.time())}.jpg")
                r = subprocess.run(["termux-camera-photo", "-c", "0", path],
                                   capture_output=True, text=True, timeout=30)
                return r.returncode == 0, f"Photo: {path}"
            return False, "termux-api not installed"
        if name == "http_request":
            method = args["method"].upper(); url = args["url"]
            try:
                if method == "GET":
                    r = http_get(url, headers=args.get("headers"), timeout=30)
                elif method == "POST":
                    r = http_post(url, headers=args.get("headers"),
                                  json=args.get("json"), timeout=30)
                else:
                    return False, f"Unsupported method: {method}"
                body = r.text[:4000]
                return True, f"Status: {r.status_code}\n{body}"
            except Exception as e:
                return False, str(e)
        if name == "web_search":
            try:
                from urllib.request import Request, urlopen
                q = args["query"]
                url = f"https://html.duckduckgo.com/html/?q={q}"
                req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
                html_body = urlopen(req, timeout=20).read().decode("utf-8",
                                                                    errors="replace")
                results = re.findall(
                    r'<a rel="nofollow" class="result__a" href="([^"]+)">'
                    r'([^<]+)</a>', html_body)[:int(args.get("max_results", 5))]
                return True, json.dumps([{"url": u, "title": t}
                                         for u, t in results], indent=2)
            except Exception as e:
                return False, str(e)
        if name == "web_fetch":
            try:
                from urllib.request import Request, urlopen
                req = Request(args["url"], headers={"User-Agent": "Mozilla/5.0"})
                html_body = urlopen(req, timeout=20).read().decode("utf-8",
                                                                    errors="replace")
                text = re.sub(r"<script.*?</script>", "", html_body, flags=re.S)
                text = re.sub(r"<style.*?</style>", "", text, flags=re.S)
                text = re.sub(r"<[^>]+>", "", text)
                text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
                mc = int(args.get("max_chars", 8000))
                return True, text[:mc] + ("…" if len(text) > mc else "")
            except Exception as e:
                return False, str(e)
        if name == "open_url":
            return d.open_url(args["url"])
        if name == "assert_http":
            try:
                r = http_get(args["url"], timeout=20)
                if r.status_code != int(args.get("status", 200)):
                    return False, f"Got status {r.status_code}, expected {args.get('status', 200)}"
                return True, f"Status {r.status_code}"
            except Exception as e:
                return False, str(e)
        if name == "write_plugin":
            try:
                pname = args["name"]
                if not pname.endswith(".py"): pname += ".py"
                safe = _safe_filename(pname)
                path = os.path.join(PLUGIN_DIR, safe)
                os.makedirs(PLUGIN_DIR, exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(args["content"])
                self.plugin_mgr = PluginManager()
                return True, (f"Plugin '{safe}' written and reloaded. "
                              f"{len(self.plugin_mgr.by_name)} total tools: "
                              + ", ".join(sorted(self.plugin_mgr.by_name)))
            except Exception as e:
                return False, str(e)
        if name == "reload_plugins":
            self.plugin_mgr = PluginManager()
            return True, (f"Reloaded {len(self.plugin_mgr.by_name)} plugins: "
                          + ", ".join(sorted(self.plugin_mgr.by_name)))
        if name == "wait":
            secs = float(args.get("seconds", 1))
            end = time.time() + secs
            while time.time() < end:
                if cancel: cancel.check()
                time.sleep(min(0.15, max(0.0, end - time.time())))
            return True, f"waited {secs}s"
        if name == "assert_file":
            path = os.path.expanduser(args["path"])
            want_exists = bool(args.get("exists", True))
            exists = os.path.exists(path)
            if exists != want_exists:
                return False, f"{path} exists={exists}, expected exists={want_exists}"
            if args.get("contains") and exists:
                s = open(path, encoding="utf-8", errors="replace").read()
                if args["contains"] not in s:
                    return False, f"'{args['contains']}' not in {path}"
            return True, f"{path} assertion passed"
        if name == "assert_cmd":
            ok, out = d.shell(args["command"], timeout=int(args.get("timeout", 30)))
            if args.get("contains") and args["contains"] not in out:
                return False, f"'{args['contains']}' not in output"
            return ok, out[:2000]
        return False, f"unknown tool: {name}"

# ============================================================================
# SCHEDULER
# ============================================================================
class ScheduleStore:
    def __init__(self, path=SCHEDULES_FILE):
        self.path = path
        self.schedules = []
        self.lock = threading.Lock()
        self._load()

    def _load(self):
        if os.path.exists(self.path):
            try:
                data = json.load(open(self.path, encoding="utf-8"))
                if isinstance(data, list): self.schedules = data
            except Exception: self.schedules = []
        self._save_unlocked()

    def _save_unlocked(self):
        try: atomic_write_json(self.path, self.schedules)
        except Exception as e: logging.warning(f"schedule save: {e}")

    def add(self, agent, input_, run_at, repeat="none"):
        if isinstance(run_at, datetime):
            run_at_str = run_at.isoformat(timespec="seconds")
        else:
            run_at_str = str(run_at)
        s = {
            "id": str(uuid.uuid4())[:8], "agent": agent, "input": input_,
            "run_at": run_at_str, "repeat": repeat or "none",
            "enabled": True, "status": "pending",
            "last_run": None, "last_output": "",
            "created": datetime.now().isoformat(timespec="seconds"),
        }
        with self.lock:
            self.schedules.append(s); self._save_unlocked()
        return dict(s)

    def remove(self, sid):
        with self.lock:
            self.schedules = [s for s in self.schedules if s["id"] != sid]
            self._save_unlocked()

    def update(self, sid, **kwargs):
        with self.lock:
            for s in self.schedules:
                if s["id"] == sid: s.update(kwargs); break
            self._save_unlocked()

    def get(self, sid):
        with self.lock:
            for s in self.schedules:
                if s["id"] == sid: return dict(s)
        return None

    def all(self):
        with self.lock: return [dict(s) for s in self.schedules]

    def due(self, now=None):
        now = now or datetime.now()
        result = []
        with self.lock:
            for s in self.schedules:
                if not s.get("enabled", True): continue
                if s.get("status") == "running": continue
                try: run_at = datetime.fromisoformat(s["run_at"])
                except Exception: continue
                if run_at <= now: result.append(dict(s))
        return result

    def mark_running(self, sid):
        self.update(sid, status="running",
                     last_run=datetime.now().isoformat(timespec="seconds"))

    def mark_done(self, sid, output):
        with self.lock:
            for s in self.schedules:
                if s["id"] != sid: continue
                s["last_output"] = (output or "")[:2000]
                repeat = s.get("repeat", "none")
                if repeat and repeat != "none":
                    s["status"] = "pending"
                    try:
                        current = datetime.fromisoformat(s["run_at"])
                        delta = {"hourly": timedelta(hours=1),
                                  "daily": timedelta(days=1),
                                  "weekly": timedelta(weeks=1)}.get(repeat)
                        if delta:
                            s["run_at"] = (current + delta).isoformat(
                                timespec="seconds")
                    except Exception: pass
                else:
                    s["status"] = "done"
                break
            self._save_unlocked()

class Scheduler:
    def __init__(self, store, manager, event_bus, tick_seconds=30):
        self.store = store; self.manager = manager
        self.event_bus = event_bus; self.tick = tick_seconds
        self._stop = threading.Event(); self._thread = None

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
        sid = sched["id"]
        self.store.mark_running(sid)

        def cb(out, sid=sid):
            try:
                self.store.mark_done(sid, out)
                self.event_bus.publish({"type": "schedule_fired",
                                         "agent": sched.get("agent"),
                                         "output": (out or "")[:200]})
            except Exception as e: logging.warning(f"schedule cb: {e}")

        try:
            self.manager.run_agent(sched.get("agent", ""), sched.get("input", ""),
                                    cb, skip_fingerprint=True)
        except Exception as e:
            logging.warning(f"schedule run_agent: {e}")
            self.store.mark_done(sid, f"error: {e}")

    def run_now(self, sid):
        s = self.store.get(sid)
        if s: self._fire(s)

# ============================================================================
# WEB SERVER
# ============================================================================
WEB_HTML = r'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, user-scalable=no, viewport-fit=cover">
<meta name="theme-color" content="#0e1116">
<meta name="mobile-web-app-capable" content="yes">
<title>TMEX</title>
<style>
:root {
  --bg:#0e1116; --panel:#161b22; --panel-alt:#1c2230; --border:#2a3140;
  --text:#e6edf3; --dim:#8b949e; --accent:#58a6ff; --accent-hi:#79c0ff;
  --ok:#3fb950; --warn:#d29922; --err:#f85149; --purple:#bc8cff;
  --mono:'Menlo','Consolas',monospace;
}
* { box-sizing:border-box; -webkit-tap-highlight-color:transparent; }
html, body { margin:0; padding:0; height:100%; background:var(--bg); color:var(--text);
  font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;
  font-size:14px; overflow:hidden; }
body { display:flex; flex-direction:column; }
#header { display:flex; align-items:center; gap:6px; padding:8px 12px;
  background:var(--panel); border-bottom:1px solid var(--border); flex-shrink:0; }
#header h1 { margin:0; font-size:15px; font-weight:600; }
#header button { background:none; border:1px solid var(--border); color:var(--text);
  padding:4px 8px; border-radius:4px; font-size:13px; cursor:pointer; }
#status { font-size:11px; color:var(--dim); margin-left:auto; text-align:right;
  max-width:50%; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
#status .mode-root { color:var(--ok); }
#status .mode-adb { color:var(--accent); }
#status .mode-none { color:var(--err); }
#session-bar { display:flex; align-items:center; gap:4px; padding:6px 12px;
  background:var(--panel); border-bottom:1px solid var(--border); flex-shrink:0;
  overflow-x:auto; font-size:12px; }
#session-bar select { background:var(--panel-alt); color:var(--text);
  border:1px solid var(--border); border-radius:4px; padding:3px 6px;
  font-size:12px; max-width:180px; }
#session-bar button { background:var(--panel-alt); color:var(--text);
  border:1px solid var(--border); border-radius:4px; padding:3px 8px;
  font-size:11px; cursor:pointer; white-space:nowrap; }
#chat { flex:1; overflow-y:auto; padding:12px; display:flex;
  flex-direction:column; gap:6px; -webkit-overflow-scrolling:touch; }
.msg { word-wrap:break-word; white-space:pre-wrap; line-height:1.45;
  font-size:13px; }
.msg.user { align-self:flex-end; background:#1f3a5f; border-radius:12px 12px 4px 12px;
  padding:8px 12px; max-width:85%; }
.msg.agent { align-self:flex-start; background:var(--panel);
  border-radius:12px 12px 12px 4px; padding:8px 12px; max-width:95%; }
.msg.tool { font-family:var(--mono); font-size:11px; color:var(--dim);
  padding:2px 8px; margin-left:8px; border-left:2px solid var(--border); }
.msg.tool.ok { color:var(--ok); border-left-color:var(--ok); }
.msg.tool.fail { color:var(--err); border-left-color:var(--err); }
.msg.phase { font-size:11px; color:var(--dim); font-style:italic; padding:2px 8px; }
.msg.error { color:var(--err); background:#3a1a1a; padding:8px 12px;
  border-radius:6px; font-size:12px; }
#input-area { background:var(--panel); border-top:1px solid var(--border);
  padding:8px 12px; flex-shrink:0; padding-bottom:calc(8px + env(safe-area-inset-bottom)); }
#input-top { display:flex; gap:6px; margin-bottom:6px; }
#agent-select { flex:1; background:var(--panel-alt); color:var(--text);
  border:1px solid var(--border); border-radius:4px; padding:5px 8px; font-size:13px; }
#long-term-toggle { display:flex; align-items:center; gap:4px; font-size:11px;
  color:var(--dim); white-space:nowrap; }
#input-bottom { display:flex; gap:6px; align-items:flex-end; }
#input { flex:1; background:var(--panel-alt); color:var(--text);
  border:1px solid var(--border); border-radius:6px; padding:8px;
  font-family:inherit; font-size:14px; resize:none; min-height:44px; max-height:200px; }
#input:focus { outline:none; border-color:var(--accent); }
#send, #stop { padding:8px 14px; border-radius:6px; border:none; font-size:13px;
  font-weight:600; cursor:pointer; min-height:44px; }
#send { background:var(--accent); color:#0b1220; }
#send:disabled { background:var(--border); color:var(--dim); }
#stop { background:#a3261d; color:white; display:none; }
.modal-bg { position:fixed; inset:0; background:rgba(0,0,0,0.7);
  display:flex; align-items:center; justify-content:center; z-index:100;
  padding:16px; }
.modal { background:var(--panel); border:1px solid var(--border); border-radius:10px;
  padding:16px; max-width:500px; width:100%; max-height:85vh; overflow-y:auto; }
.modal h3 { margin:0 0 12px; font-size:15px; }
.modal p { margin:0 0 16px; font-size:13px; white-space:pre-wrap; word-break:break-word; }
.modal-buttons { display:flex; gap:8px; justify-content:flex-end; flex-wrap:wrap; }
.modal-buttons button { padding:8px 16px; border-radius:6px;
  border:1px solid var(--border); background:var(--panel-alt); color:var(--text);
  font-size:13px; cursor:pointer; }
.modal-buttons button.primary { background:var(--accent); color:#0b1220;
  border-color:var(--accent); font-weight:600; }
.modal-buttons button.danger { background:var(--err); color:white; border-color:var(--err); }
.modal textarea, .modal input[type=text], .modal input[type=password] {
  width:100%; background:var(--panel-alt); color:var(--text);
  border:1px solid var(--border); border-radius:6px; padding:8px;
  font-family:inherit; font-size:13px; margin-bottom:12px; }
.modal textarea { min-height:80px; resize:vertical; }
.modal label { display:block; font-size:12px; color:var(--dim); margin-bottom:4px; }
.modal label.inline { display:flex; align-items:center; gap:6px; color:var(--text);
  font-size:13px; margin-bottom:8px; }
.modal input[type=checkbox] { width:auto; }
.modal hr { border:none; border-top:1px solid var(--border); margin:12px 0; }
.modal table { width:100%; font-size:12px; border-collapse:collapse; margin:8px 0; }
.modal table th { text-align:left; padding:4px 6px; border-bottom:1px solid var(--border);
  color:var(--dim); font-weight:600; }
.modal table td { padding:4px 6px; border-bottom:1px solid #1c2230; }
</style>
</head>
<body>
<div id="header">
  <h1>TMEX</h1>
  <button onclick="openSettings()">⚙</button>
  <button onclick="openPlugins()">🧩</button>
  <button onclick="openSchedules()">📅</button>
  <div id="status">connecting...</div>
</div>
<div id="session-bar">
  <select id="session-select" onchange="switchSession(this.value)"></select>
  <button onclick="newSession()">+ New</button>
  <button onclick="renameSession()">Rename</button>
  <button onclick="deleteSession()">Delete</button>
</div>
<div id="chat"></div>
<div id="input-area">
  <div id="input-top">
    <select id="agent-select"></select>
    <label id="long-term-toggle"><input type="checkbox" id="long-term-cb"> Long-term</label>
  </div>
  <div id="input-bottom">
    <textarea id="input" placeholder="Ask TMEX to do something on your Android..." rows="1"></textarea>
    <button id="stop" onclick="stopRun()">■</button>
    <button id="send" onclick="sendMessage()">Send</button>
  </div>
</div>
<div id="modals"></div>
<script>
let lastEventId = 0, isRunning = false, currentAgent = null, sessions = [];

function $(id) { return document.getElementById(id); }
function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
async function api(path, opts) {
  const r = await fetch(path, opts);
  return await r.json();
}
function addMessage(role, text, extra) {
  const chat = $('chat');
  const div = document.createElement('div');
  div.className = 'msg ' + role + (extra ? ' ' + extra : '');
  div.textContent = text;
  chat.appendChild(div);
  chat.scrollTop = chat.scrollHeight;
  return div;
}
function addTool(text, ok) { return addMessage('tool', text, ok === true ? 'ok' : (ok === false ? 'fail' : '')); }
function addPhase(text) { return addMessage('phase', text); }
function clearChat() { $('chat').innerHTML = ''; }

async function pollLoop() {
  try {
    const data = await api(`/api/poll?since=${lastEventId}&timeout=30`);
    if (data.events && data.events.length) {
      for (const ev of data.events) handleEvent(ev);
      lastEventId = data.next_id;
    }
  } catch (e) {}
  setTimeout(pollLoop, 80);
}
function handleEvent(ev) {
  switch (ev.type) {
    case 'agent_event': handleAgentEvent(ev.kind, ev.payload); break;
    case 'confirm_request': showConfirmModal(ev); break;
    case 'run_start':
      isRunning = true; $('send').disabled = true;
      $('stop').style.display = 'block'; break;
    case 'run_end':
      isRunning = false; $('send').disabled = false;
      $('stop').style.display = 'none'; break;
    case 'schedule_fired':
      addPhase(`📅 Schedule: ${ev.agent} → ${(ev.output||'').slice(0,80)}`); break;
  }
}
function handleAgentEvent(kind, payload) {
  if (kind === 'phase') addPhase(payload);
  else if (kind === 'step') {
    const [i, total, desc, state] = payload;
    const mark = {running:'▶', ok:'✓', fail:'✕', cancelled:'⊘'}[state] || '•';
    addTool(`[${i}/${total}] ${mark} ${desc}`,
            state === 'ok' ? true : (state === 'fail' ? false : null));
  } else if (kind === 'stream') addMessage('agent', String(payload));
}
async function sendMessage() {
  if (isRunning) return;
  const input = $('input').value.trim();
  const agent = $('agent-select').value;
  const longTerm = $('long-term-cb').checked;
  if (!input) return;
  addMessage('user', input);
  $('input').value = ''; $('input').style.height = 'auto';
  try {
    await api('/api/run', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({agent, input, long_term: longTerm})
    });
  } catch (e) { addMessage('error', 'Failed: ' + e); }
}
async function stopRun() { try { await api('/api/cancel', {method:'POST'}); } catch(e){} }

function showConfirmModal(ev) {
  const modal = document.createElement('div');
  modal.className = 'modal-bg';
  let body = `<h3>${escapeHtml(ev.title || 'Confirm')}</h3>
              <p>${escapeHtml(ev.message || '')}</p>`;
  let buttons = '';
  if (ev.kind === 'yesno') {
    buttons = `<button class="primary" onclick="answerConfirm('${ev.req_id}', true)">Confirm</button>
               <button class="danger" onclick="answerConfirm('${ev.req_id}', false)">Cancel</button>`;
  } else if (ev.kind === 'input') {
    body += `<input type="text" id="confirm-input-${ev.req_id}" value="${escapeHtml(ev.default || '')}">`;
    buttons = `<button class="primary" onclick="answerInput('${ev.req_id}')">OK</button>
               <button onclick="answerConfirm('${ev.req_id}', null)">Cancel</button>`;
  } else if (ev.kind === 'choice') {
    const opts = ev.options || [];
    buttons = opts.map((o, i) => `<button${i===0?' class="primary"':''}
      onclick='answerConfirm(${JSON.stringify(ev.req_id)}, ${JSON.stringify(o)})'>${escapeHtml(o)}</button>`).join('');
  }
  modal.innerHTML = `<div class="modal">${body}<div class="modal-buttons">${buttons}</div></div>`;
  $('modals').appendChild(modal);
}
async function answerConfirm(reqId, value) {
  await api('/api/confirm', {
    method: 'POST', headers: {'Content-Type':'application/json'},
    body: JSON.stringify({req_id: reqId, value})
  });
  $('modals').innerHTML = '';
}
function answerInput(reqId) {
  const val = $('confirm-input-' + reqId).value;
  answerConfirm(reqId, val);
}
async function refreshSessions() {
  const data = await api('/api/sessions');
  sessions = data.sessions || [];
  const sel = $('session-select'); sel.innerHTML = '';
  for (const s of sessions) {
    const opt = document.createElement('option');
    opt.value = s.id;
    opt.textContent = (s.title || 'Untitled') + (s.current ? ' ●' : '');
    if (s.current) opt.selected = true;
    sel.appendChild(opt);
  }
}
async function switchSession(id) {
  await api('/api/sessions/switch', {method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({id})});
  clearChat(); await loadSessionMessages(); await refreshSessions();
}
async function loadSessionMessages() {
  const data = await api('/api/session/messages');
  for (const m of (data.messages || [])) {
    addMessage(m.role === 'user' ? 'user' : 'agent', m.content);
  }
}
async function newSession() {
  await api('/api/sessions/new', {method:'POST'});
  clearChat(); await refreshSessions();
}
async function renameSession() {
  const id = $('session-select').value;
  const cur = sessions.find(s => s.id === id);
  const title = prompt('New title:', cur?.title || '');
  if (title === null) return;
  await api('/api/sessions/rename', {method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({id, title})});
  await refreshSessions();
}
async function deleteSession() {
  const id = $('session-select').value;
  if (!confirm('Delete this session?')) return;
  await api('/api/sessions/delete', {method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({id})});
  clearChat(); await refreshSessions();
}
async function refreshAgents() {
  const data = await api('/api/agents');
  const sel = $('agent-select'); sel.innerHTML = '';
  for (const a of (data.agents || [])) {
    const opt = document.createElement('option');
    opt.value = a.name;
    opt.textContent = `${a.name} (${a.type})`;
    sel.appendChild(opt);
  }
  const def = (data.agents || []).find(a => a.name === 'Android Auto-Pilot');
  if (def) sel.value = def.name;
}
async function openSettings() {
  const data = await api('/api/settings');
  const s = data.settings; const keys = s.keys || {};
  let html = `<div class="modal" style="max-width:520px">
    <h3>Settings</h3>
    <label class="inline"><input type="checkbox" id="s-auto-confirm" ${s.auto_confirm ? 'checked':''}> Auto-confirm all actions (⚠)</label>
    <label class="inline"><input type="checkbox" id="s-dry-run" ${s.dry_run ? 'checked':''}> Dry run (plan only)</label>
    <label class="inline"><input type="checkbox" id="s-strict" ${s.strict_mode ? 'checked':''}> Strict mode</label>
    <label class="inline"><input type="checkbox" id="s-supervisor" ${s.supervisor_enabled ? 'checked':''}> Supervisor verify</label>
    <hr><h4 style="margin:0 0 8px;font-size:13px">API Keys</h4>`;
  for (const p of ['openai','anthropic','gemini','deepseek','groq','openrouter','mistral']) {
    html += `<label>${p}</label><input type="password" id="key-${p}" value="${escapeHtml(keys[p]||'')}" placeholder="sk-...">`;
  }
  html += `<div class="modal-buttons">
    <button class="primary" onclick="saveSettings()">Save</button>
    <button onclick="closeModal()">Cancel</button>
  </div></div>`;
  const m = document.createElement('div'); m.className = 'modal-bg'; m.innerHTML = html;
  $('modals').appendChild(m);
}
async function saveSettings() {
  const keys = {};
  for (const p of ['openai','anthropic','gemini','deepseek','groq','openrouter','mistral']) {
    const v = $('key-'+p).value.trim(); if (v) keys[p] = v;
  }
  await api('/api/settings', {method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({
      auto_confirm: $('s-auto-confirm').checked,
      dry_run: $('s-dry-run').checked,
      strict_mode: $('s-strict').checked,
      supervisor_enabled: $('s-supervisor').checked,
      keys
    })});
  closeModal();
}
function closeModal() { const m = $('modals'); if (m.lastChild) m.removeChild(m.lastChild); }
async function openPlugins() {
  const data = await api('/api/plugins');
  const list = (data.plugins || []).map(p => `<li>${escapeHtml(p)}</li>`).join('');
  const m = document.createElement('div'); m.className = 'modal-bg';
  m.innerHTML = `<div class="modal">
    <h3>Plugins (${(data.plugins||[]).length})</h3>
    <p><code>${escapeHtml(data.dir)}</code></p>
    <ul>${list || '<li>(none)</li>'}</ul>
    <div class="modal-buttons">
      <button class="primary" onclick="reloadPlugins()">Reload</button>
      <button onclick="closeModal()">Close</button>
    </div></div>`;
  $('modals').appendChild(m);
}
async function reloadPlugins() {
  await api('/api/plugins/reload', {method:'POST'});
  closeModal(); openPlugins();
}
async function openSchedules() {
  const data = await api('/api/schedules');
  const rows = (data.schedules || []).map(s => `<tr>
    <td>${escapeHtml(s.run_at.replace('T',' ').slice(0,16))}</td>
    <td>${escapeHtml(s.agent)}</td>
    <td>${escapeHtml(s.repeat)}</td>
    <td>${escapeHtml(s.status)}</td>
    <td><button onclick="deleteSchedule('${s.id}')">×</button></td></tr>`).join('');
  const m = document.createElement('div'); m.className = 'modal-bg';
  m.innerHTML = `<div class="modal" style="max-width:640px">
    <h3>Scheduled Tasks</h3>
    <table><thead><tr><th>When</th><th>Agent</th><th>Repeat</th><th>Status</th><th></th></tr></thead>
    <tbody>${rows || '<tr><td colspan="5">(none)</td></tr>'}</tbody></table>
    <div class="modal-buttons">
      <button class="primary" onclick="newSchedule()">+ New</button>
      <button onclick="closeModal()">Close</button>
    </div></div>`;
  $('modals').appendChild(m);
}
async function newSchedule() {
  const agent = prompt('Agent name:', 'Android Auto-Pilot'); if (!agent) return;
  const input = prompt('Task input:'); if (!input) return;
  const when = prompt('When (YYYY-MM-DD HH:MM):',
    new Date(Date.now()+5*60000).toISOString().slice(0,16).replace('T',' '));
  if (!when) return;
  const repeat = prompt('Repeat: none/hourly/daily/weekly', 'none');
  await api('/api/schedules/new', {method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({agent, input, run_at: when, repeat})});
  closeModal(); openSchedules();
}
async function deleteSchedule(id) {
  await api('/api/schedules/delete', {method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({id})});
  closeModal(); openSchedules();
}
async function refreshStatus() {
  try {
    const d = await api('/api/status');
    const st = $('status');
    st.innerHTML = `<span class="mode-${d.mode}">${d.mode.toUpperCase()}</span>`
      + (d.device ? ` · ${escapeHtml(d.device)}` : '');
  } catch(e) {}
}
$('input').addEventListener('input', function() {
  this.style.height = 'auto';
  this.style.height = Math.min(this.scrollHeight, 200) + 'px';
});
$('input').addEventListener('keydown', function(e) {
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendMessage(); }
});
async function init() {
  await refreshStatus();
  await refreshAgents();
  await refreshSessions();
  await loadSessionMessages();
  pollLoop();
  setInterval(refreshStatus, 5000);
}
init();
</script>
</body>
</html>'''

class WebState:
    def __init__(self):
        self.device = None
        self.manager = None
        self.event_bus = None
        self.confirm = None
        self.schedule_store = None
        self.scheduler = None
        self.plugin_mgr = None

def make_handler(state):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            pass

        def _send_json(self, data, status=200):
            body = json.dumps(data, default=str).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self):
            length = int(self.headers.get("Content-Length", 0))
            if length == 0: return {}
            try: return json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception: return {}

        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()

        def do_GET(self):
            parsed = urlparse(self.path)
            path = parsed.path
            if path == "/" or path == "/index.html":
                body = WEB_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body); return
            if path == "/api/poll":
                qs = parse_qs(parsed.query)
                since = int(qs.get("since", ["0"])[0])
                timeout = int(qs.get("timeout", ["30"])[0])
                events, next_id = state.event_bus.wait_since(since, timeout)
                self._send_json({"events": events, "next_id": next_id}); return
            if path == "/api/status":
                d = state.device
                self._send_json({
                    "mode": d.mode,
                    "device": d.device_info.get("model", "") if d.mode != "none" else "",
                    "android": d.device_info.get("android", ""),
                    "serial": d.serial,
                }); return
            if path == "/api/sessions":
                sessions = []
                for s in state.manager.sessions.list():
                    sessions.append({
                        "id": s.id, "title": s.title,
                        "current": s.id == state.manager.sessions.current_id,
                        "message_count": len(s.messages),
                    })
                self._send_json({"sessions": sessions}); return
            if path == "/api/session/messages":
                ses = state.manager.sessions.current()
                self._send_json({"messages": ses.messages if ses else []}); return
            if path == "/api/agents":
                agents = []
                for name in state.manager.get_agent_names():
                    a = state.manager.get_agent(name)
                    agents.append({"name": name, "type": a.get("type", "?"),
                                    "description": a.get("description", "")})
                self._send_json({"agents": agents}); return
            if path == "/api/settings":
                self._send_json({"settings": state.manager.settings}); return
            if path == "/api/plugins":
                self._send_json({
                    "plugins": sorted(state.plugin_mgr.by_name),
                    "dir": PLUGIN_DIR,
                }); return
            if path == "/api/schedules":
                self._send_json({"schedules": state.schedule_store.all()}); return
            self.send_response(404); self.end_headers()

        def do_POST(self):
            path = urlparse(self.path).path
            data = self._read_json()
            if path == "/api/run":
                agent = data.get("agent", "Android Auto-Pilot")
                inp = data.get("input", "")
                lt = bool(data.get("long_term", False))
                def cb(out): pass
                state.manager.run_agent(agent, inp, cb, long_term=lt)
                self._send_json({"ok": True}); return
            if path == "/api/cancel":
                state.manager.cancel_current()
                self._send_json({"ok": True}); return
            if path == "/api/confirm":
                req_id = data.get("req_id")
                value = data.get("value")
                ok = state.confirm.answer(req_id, value) if req_id else False
                self._send_json({"ok": ok}); return
            if path == "/api/sessions/new":
                ses = state.manager.sessions.create(title="")
                self._send_json({"id": ses.id}); return
            if path == "/api/sessions/switch":
                sid = data.get("id", "")
                ok = state.manager.sessions.set_current(sid)
                self._send_json({"ok": ok}); return
            if path == "/api/sessions/rename":
                ok = state.manager.sessions.rename(data.get("id", ""),
                                                    data.get("title", ""))
                self._send_json({"ok": ok}); return
            if path == "/api/sessions/delete":
                ok = state.manager.sessions.delete(data.get("id", ""))
                self._send_json({"ok": ok}); return
            if path == "/api/settings":
                s = state.manager.settings
                for k in ("auto_confirm", "dry_run", "strict_mode",
                           "supervisor_enabled"):
                    if k in data: s[k] = bool(data[k])
                if "keys" in data:
                    s["keys"] = data["keys"]
                state.manager.save_settings()
                state.confirm.auto_yes = bool(s.get("auto_confirm", False))
                self._send_json({"ok": True}); return
            if path == "/api/plugins/reload":
                state.plugin_mgr = PluginManager()
                state.manager.plugin_mgr = state.plugin_mgr
                self._send_json({"plugins": sorted(state.plugin_mgr.by_name)}); return
            if path == "/api/schedules/new":
                try:
                    run_at = data.get("run_at", "")
                    try:
                        dt = datetime.strptime(run_at.replace("T", " ")[:16],
                                                "%Y-%m-%d %H:%M")
                        run_at = dt.isoformat(timespec="seconds")
                    except Exception: pass
                    s = state.schedule_store.add(
                        agent=data.get("agent", "Android Auto-Pilot"),
                        input_=data.get("input", ""),
                        run_at=run_at,
                        repeat=data.get("repeat", "none"))
                    self._send_json({"ok": True, "id": s["id"]}); return
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e)}, 400); return
            if path == "/api/schedules/delete":
                state.schedule_store.remove(data.get("id", ""))
                self._send_json({"ok": True}); return
            self.send_response(404); self.end_headers()

    return Handler

# ============================================================================
# HOME-SCREEN SHORTCUT
# ============================================================================
def install_home_shortcut(script_path):
    shortcuts = os.path.join(os.path.expanduser("~"), ".shortcuts")
    os.makedirs(shortcuts, exist_ok=True)
    sh = os.path.join(shortcuts, "tmex.sh")
    with open(sh, "w") as f:
        f.write("#!/data/data/com.termux/files/usr/bin/sh\n"
                f"cd {os.path.dirname(os.path.abspath(script_path))}\n"
                f"python3 {os.path.abspath(script_path)}\n")
    os.chmod(sh, 0o755)
    print(f"[shortcut] Created {sh}", file=sys.stderr)
    print("[shortcut] Install Termux:Widget from F-Droid, then add a widget "
          "to your home screen and point it at tmex.sh", file=sys.stderr)

def check_deps():
    missing = []
    if not REQUESTS_AVAILABLE: missing.append("requests")
    if not PIL_AVAILABLE: missing.append("Pillow")
    return missing

# ============================================================================
# MAIN
# ============================================================================
def headless_run(device, manager, confirm, event_bus, agent_name, user_input):
    done = threading.Event()
    result = {"out": ""}
    def cb(out): result["out"] = out; done.set()
    manager.run_agent(agent_name, user_input, cb)
    done.wait(timeout=600)
    print(result["out"])
    return 0

def selftest():
    print(f"TMEX {VERSION} — self-test")
    print("=" * 60)
    print("\n[1] SystemInfo")
    info = SystemInfo.detect()
    for k in ("os", "release", "arch", "termux", "android", "is_root"):
        print(f"  {k:10s} = {info.get(k)!r}")
    print(f"  tools      = {info['tools']}")
    print("\n[2] Device detection")
    dev = AndroidDevice()
    print(f"  mode: {dev.mode}")
    print(f"  serial: {dev.serial}")
    if dev.mode != "none":
        print(f"  info: {dev.device_info}")
        w, h = dev.screen_size()
        print(f"  screen: {w}x{h}")
    else:
        print("  no root or ADB access — root or pair via Wireless Debugging")
    print("\n[3] Plugins")
    pm = PluginManager()
    print(f"  loaded: {len(pm.by_name)} plugin(s)")
    for n in pm.by_name: print(f"    - {n}")
    print("\n[4] Tool schemas")
    names = [t["name"] for t in TOOL_SCHEMAS]
    assert len(names) == len(set(names)), "duplicate tool names"
    print(f"  {len(names)} unique schemas")
    required = ["shell", "tap", "swipe", "type_text", "screenshot",
                 "see_screen", "launch_app", "click_text", "send_sms",
                 "send_whatsapp", "device_info", "battery_status",
                 "write_plugin", "ask_user", "task_complete"]
    for r in required:
        assert r in names, f"missing: {r}"
    print(f"  all {len(required)} required tools present")
    print("\n[5] Capability coverage")
    missing = [n for n in names if n not in CAPABILITIES]
    print(f"  {len(missing)} tools without capability mapping")
    if missing: print(f"  ⚠ {missing}")
    print("\n[6] Session store")
    store = SessionStore()
    print(f"  {len(store.list())} session(s), current={store.current_id[:12]}")
    print("\n[7] Schedule store round-trip")
    tmp = os.path.join(tempfile.gettempdir(), f"st_{uuid.uuid4().hex[:6]}.json")
    try:
        sstore = ScheduleStore(path=tmp)
        s = sstore.add("Shell", "echo hi",
                        datetime.now() + timedelta(minutes=5))
        assert s["id"]
        assert len(sstore.all()) == 1
        sstore.update(s["id"], enabled=False)
        assert sstore.get(s["id"])["enabled"] is False
        sstore.remove(s["id"])
        assert len(sstore.all()) == 0
        print("  add/update/remove — OK")
    finally:
        if os.path.exists(tmp): os.remove(tmp)
    print("\n[8] LLM adapter shapes")
    from_oai = _openai_tools(TOOL_SCHEMAS[:2])
    assert from_oai[0]["type"] == "function"
    from_ant = _anthropic_tools(TOOL_SCHEMAS[:2])
    assert "input_schema" in from_ant[0]
    from_gem = _gemini_tools(TOOL_SCHEMAS[:2])
    assert "function_declarations" in from_gem[0]
    print("  openai / anthropic / gemini — OK")
    print("\n[9] Vision table")
    for p in ("openai", "anthropic", "gemini"):
        v = PROVIDER_META[p].get("vision_models", [])
        assert v, f"{p} missing vision"
    assert _model_supports_vision("openai", "gpt-4o")
    assert not _model_supports_vision("deepseek", "deepseek-chat")
    print("  vision detection — OK")
    print("\nSelf-test complete. Run `python3 tmex.py` to start the UI.")
    return 0

def main():
    parser = argparse.ArgumentParser(description="TMEX — Android AI agent")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--agent", default="Android Auto-Pilot")
    parser.add_argument("--input", default="")
    parser.add_argument("--port", type=int, default=WEB_PORT_DEFAULT)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--no-shortcut", action="store_true")
    args = parser.parse_args()
    if args.selftest: return selftest()
    print(f"TMEX {VERSION}", file=sys.stderr)
    missing = check_deps()
    if missing:
        print(f"[deps] Missing: {missing}", file=sys.stderr)
        print(f"[deps] Install with: pip install {' '.join(missing)}",
              file=sys.stderr)
    dev = AndroidDevice()
    print(f"[device] {dev}", file=sys.stderr)
    if dev.mode == "none":
        print("[device] No root or ADB access. Pair via Wireless Debugging:",
              file=sys.stderr)
        print("  1. Settings → Developer options → Wireless debugging → ON", file=sys.stderr)
        print("  2. Tap 'Pair device with pairing code'", file=sys.stderr)
        print("  3. In Termux: adb pair localhost:<pair_port>   (enter 6-digit code)", file=sys.stderr)
        print("  4. adb connect localhost:<debug_port>", file=sys.stderr)
        print("  5. Restart TMEX", file=sys.stderr)
    else:
        print(f"[device] Connected: {dev.device_info.get('model','?')} "
              f"Android {dev.device_info.get('android','?')}", file=sys.stderr)
    event_bus = EventBus()
    confirm = WebConfirmBroker(event_bus)
    manager = AgentManager(dev, confirm, event_bus)
    confirm.auto_yes = bool(manager.settings.get("auto_confirm", False))
    plugin_mgr = manager.plugin_mgr
    sched_store = ScheduleStore()
    scheduler = Scheduler(sched_store, manager, event_bus)
    if args.headless:
        if not args.input:
            print("--headless requires --input", file=sys.stderr); return 1
        confirm.auto_yes = True
        return headless_run(dev, manager, confirm, event_bus,
                             args.agent, args.input)
    state = WebState()
    state.device = dev
    state.manager = manager
    state.event_bus = event_bus
    state.confirm = confirm
    state.schedule_store = sched_store
    state.scheduler = scheduler
    state.plugin_mgr = plugin_mgr
    scheduler.start()
    handler = make_handler(state)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"[web] {url}", file=sys.stderr)
    print(f"[web] Plugins: {sorted(plugin_mgr.by_name)}", file=sys.stderr)
    print(f"[web] Scheduler: {'on' if scheduler else 'off'}", file=sys.stderr)
    if not args.no_shortcut:
        try: install_home_shortcut(__file__)
        except Exception as e:
            print(f"[shortcut] failed: {e}", file=sys.stderr)
    if not args.no_browser:
        try:
            if has_tool("termux-open-url"):
                subprocess.Popen(["termux-open-url", url],
                                  stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL)
            elif has_tool("am"):
                subprocess.Popen(["am", "start", "-a",
                                  "android.intent.action.VIEW", "-d", url],
                                  stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL)
            else:
                webbrowser.open(url)
        except Exception as e:
            print(f"[web] Could not auto-open browser: {e}", file=sys.stderr)
    print(f"[web] Open {url} in your browser. Ctrl+C to stop.", file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[web] Stopping…", file=sys.stderr)
        scheduler.stop()
        server.shutdown()
    return 0

if __name__ == "__main__":
    sys.exit(main())