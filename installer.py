#!/usr/bin/env python3
"""OpenCode Custom Provider Installer - UI web lokal, tanpa dependency eksternal."""

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib import error as urlerror
from urllib import parse as urlparse
from urllib import request as urlrequest

# Saat dibangun tanpa console (--noconsole), stdout/stderr tidak tersedia.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    HERE = sys._MEIPASS  # folder sementara PyInstaller saat dijalankan sebagai .exe
else:
    HERE = os.path.dirname(os.path.abspath(__file__))
HTML_PATH = os.path.join(HERE, "index.html")
DEFAULT_CONFIG = os.path.join(os.path.expanduser("~"), ".config", "opencode", "opencode.json")

TIMEOUT_HOST = 10
TIMEOUT_MODEL = 60  # model reasoning bisa lambat sebelum memberi balasan

KV_RE = re.compile(
    r"^\s*(api_key|api_host|api_base|base_url|host|model|models)\s*=\s*(.+?)\s*$",
    re.IGNORECASE | re.MULTILINE,
)


# --------------------------------------------------------------------------- #
# Pembersihan input
# --------------------------------------------------------------------------- #

def extract_kv(text):
    """Ambil nilai dari format 'api_key=...', 'api_host=...', 'model=...'."""
    found = {}
    for match in KV_RE.finditer(text or ""):
        found.setdefault(match.group(1).lower(), match.group(2).strip().strip('"').strip("'"))
    return found


def as_text(value):
    """Terima string, list model, atau None dari UI dengan aman."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value)
    return str(value)


def clean_host(raw):
    text = as_text(raw).strip().strip('"').strip("'")
    if not text:
        return ""
    kv = extract_kv(text)
    for name in ("api_host", "api_base", "base_url", "host"):
        if name in kv:
            text = kv[name]
            break
    text = text.strip().strip('"').strip("'")
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", text):
        text = "https://" + text
    parts = urlparse.urlsplit(text)
    if not parts.netloc:
        return ""
    path = parts.path.rstrip("/")
    for suffix in ("/chat/completions", "/completions", "/models", "/chat"):
        if path.endswith(suffix):
            path = path[: -len(suffix)]
            break
    if not path:
        path = "/v1"
    return urlparse.urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, "", ""))


def clean_key(raw):
    text = as_text(raw).strip().strip('"').strip("'")
    kv = extract_kv(text)
    if "api_key" in kv:
        text = kv["api_key"]
    text = text.strip().strip('"').strip("'")
    if text.lower().startswith("authorization:"):
        text = text.split(":", 1)[1].strip()
    if text.lower().startswith("bearer "):
        text = text[7:].strip()
    return text


def clean_models(raw):
    text = as_text(raw)
    kv = extract_kv(text)
    if "models" in kv:
        text = kv["models"]
    elif "model" in kv:
        text = kv["model"]
    result, seen = [], set()
    for part in re.split(r"[\s,;]+", text):
        part = part.strip().strip('"').strip("'")
        if part and part not in seen:
            seen.add(part)
            result.append(part)
    return result


def clean_pid(raw):
    pid = (raw or "").strip().lower()
    return re.sub(r"[^a-z0-9._-]+", "-", pid).strip("-")


def derive_pid(host):
    if not host:
        return "custom"
    hostname = urlparse.urlsplit(host).hostname or ""
    labels = [label for label in hostname.split(".") if label]
    if labels and labels[0] in ("api", "www", "gateway"):
        labels = labels[1:]
    return clean_pid(labels[0]) if labels else "custom"


def derive_pname(pid):
    words = [w for w in re.split(r"[-_.]+", pid or "") if w]
    return " ".join(w[:1].upper() + w[1:] for w in words) or (pid or "")


def find_configs():
    """Cari file config OpenCode di lokasi umum (global dan project dari cwd ke atas)."""
    candidates = []
    roots = []
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        roots.append(os.path.join(xdg, "opencode"))
    roots.append(os.path.join(os.path.expanduser("~"), ".config", "opencode"))
    for root in roots:
        for name in ("opencode.json", "opencode.jsonc"):
            candidates.append(os.path.join(root, name))
    current = os.getcwd()
    while True:
        for rel in (("opencode.json",), ("opencode.jsonc",), (".opencode", "opencode.json"), (".opencode", "opencode.jsonc")):
            candidates.append(os.path.join(current, *rel))
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    seen, result = set(), []
    for path in candidates:
        norm = os.path.normcase(os.path.abspath(path))
        if norm in seen or not os.path.isfile(path):
            continue
        seen.add(norm)
        try:
            modified = os.path.getmtime(path)
        except OSError:
            modified = 0
        result.append({"path": path, "jsonc": path.lower().endswith(".jsonc"), "modified": modified})
    result.sort(key=lambda item: (item["jsonc"], -item["modified"]))  # JSON dulu, lalu terbaru
    return result


# --------------------------------------------------------------------------- #
# Pengecekan host dan model
# --------------------------------------------------------------------------- #

def http_request(url, api_key, payload=None, timeout=30):
    headers = {"Accept": "application/json", "User-Agent": "opencode-provider-installer"}
    data = None
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urlrequest.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    try:
        with urlrequest.urlopen(req, timeout=timeout) as resp:
            return {"http": resp.status, "body": resp.read().decode("utf-8", "replace"), "error": None}
    except urlerror.HTTPError as exc:
        return {"http": exc.code, "body": exc.read().decode("utf-8", "replace"), "error": None}
    except Exception as exc:  # timeout, DNS, koneksi ditolak, ...
        return {"http": None, "body": "", "error": str(exc)}


def error_message(body):
    try:
        data = json.loads(body)
    except Exception:
        return (body or "").strip()[:300]
    err = data.get("error") if isinstance(data, dict) else None
    if isinstance(err, dict):
        return str(err.get("message") or err.get("code") or err)
    if isinstance(err, str):
        return err
    return json.dumps(data)[:300]


def check_host(host, key):
    result = {"host": host, "http": None, "ok": False, "models": [], "message": ""}
    if not host:
        result["message"] = "Host kosong atau tidak valid."
        return result
    resp = http_request(host + "/models", key, timeout=TIMEOUT_HOST)
    result["http"] = resp["http"]
    if resp["error"]:
        result["message"] = "Tidak bisa menghubungi host: " + resp["error"]
        return result
    if resp["http"] == 200:
        result["ok"] = True
        try:
            data = json.loads(resp["body"])
            for item in data.get("data") or []:
                if isinstance(item, dict) and item.get("id"):
                    result["models"].append(item["id"])
        except Exception:
            pass
        result["message"] = "Host aktif." + (
            " %d model terdaftar di server." % len(result["models"]) if result["models"] else ""
        )
    elif resp["http"] in (401, 403):
        result["message"] = "Host aktif tapi key ditolak (HTTP %d): %s" % (resp["http"], error_message(resp["body"]))
    else:
        result["message"] = "HTTP %s: %s" % (resp["http"], error_message(resp["body"]))
    return result


def check_model(host, key, model, known=None):
    result = {"model": model, "http": None, "status": "error", "message": "", "in_catalog": None}
    if isinstance(known, list) and known:
        result["in_catalog"] = model in known
    if not host or not model:
        result["message"] = "Host atau model kosong."
        return result
    payload = {"model": model, "messages": [{"role": "user", "content": "Hi"}], "max_tokens": 8}
    resp = http_request(host + "/chat/completions", key, payload, timeout=TIMEOUT_MODEL)
    result["http"] = resp["http"]
    if resp["error"]:
        low = resp["error"].lower()
        result["status"] = "timeout" if ("timed out" in low or "timeout" in low) else "unreachable"
        result["message"] = resp["error"]
        return result
    if resp["http"] == 200:
        result["status"] = "ok"
        result["message"] = "Model tersedia dan merespons."
        return result
    message = error_message(resp["body"])
    low = message.lower()
    if resp["http"] == 404 or "not available" in low or "model_not_found" in low or "not found" in low:
        result["status"] = "unavailable"
    elif resp["http"] == 401 or "invalid api key" in low or "unauthorized" in low or "invalid_api_key" in low:
        result["status"] = "auth"
    elif "not a chat model" in low:
        result["status"] = "not_chat"
    elif resp["http"] == 402 or "balance" in low or "insufficient_quota" in low or "quota" in low or "exhausted" in low:
        result["status"] = "no_balance"
    elif resp["http"] == 429 or "rate limit" in low:
        result["status"] = "rate_limit"
    result["message"] = message
    return result


# --------------------------------------------------------------------------- #
# Install ke config OpenCode
# --------------------------------------------------------------------------- #

def install_provider(config_path, pid, pname, host, key, models):
    path = os.path.expanduser(config_path or DEFAULT_CONFIG)
    if not pid or not host or not key or not models:
        return {"ok": False, "message": "Provider ID, host, API key, dan minimal satu model harus diisi."}
    created = False
    if not os.path.exists(path):
        try:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"$schema": "https://opencode.ai/config.json"}, fh, indent=2)
                fh.write("\n")
            created = True
        except OSError as exc:
            return {"ok": False, "message": "Config tidak ditemukan dan gagal dibuat: %s" % exc}
    try:
        with open(path, encoding="utf-8-sig") as fh:  # toleran terhadap BOM dari Notepad
            raw = fh.read()
        cfg = json.loads(raw)
    except json.JSONDecodeError as exc:
        return {
            "ok": False,
            "message": "Config bukan JSON valid (%s). Jika ini .jsonc yang berisi komentar, arahkan ke opencode.json." % exc,
        }
    except OSError as exc:
        return {"ok": False, "message": "Gagal membaca config: %s" % exc}

    providers = cfg.setdefault("provider", {})
    entry = providers.get(pid)
    already = isinstance(entry, dict)
    old_models = set(entry.get("models", {})) if already else set()
    old_options = entry.get("options", {}) if already else {}
    same_endpoint = old_options.get("baseURL") == host and old_options.get("apiKey") == key
    name_changed = bool(already and pname and entry.get("name") != pname)
    new_models = [model for model in models if model not in old_models]

    disabled = cfg.get("disabled_providers")
    reenabled = isinstance(disabled, list) and pid in disabled

    if already and not new_models and same_endpoint and not name_changed and not reenabled:
        return {
            "ok": True,
            "status": "already",
            "message": "Provider '%s' sudah terpasang dengan konfigurasi yang sama." % pid,
            "provider": pid,
            "provider_name": entry.get("name") or pid,
            "models": list(entry.get("models", {})),
            "added": [],
            "path": path,
            "backup": None,
        }

    entry = providers.setdefault(pid, {})
    entry["npm"] = "@ai-sdk/openai-compatible"
    entry["name"] = pname or entry.get("name") or pid
    options = entry.setdefault("options", {})
    options["baseURL"] = host
    options["apiKey"] = key
    model_map = entry.setdefault("models", {})
    for model in models:
        model_map.setdefault(model, {"name": model})
    if reenabled:
        disabled.remove(pid)

    backup = None
    if not created:
        backup = path + ".bak-" + datetime.now().strftime("%Y%m%d-%H%M%S")
        shutil.copy2(path, backup)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(cfg, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, path)

    if not already:
        status = "installed"
        message = "Provider '%s' berhasil dipasang dan bisa Anda gunakan." % pid
        if created:
            message = "Config baru dibuat di %s. %s" % (path, message)
    else:
        status = "updated"
        changes = []
        if new_models:
            changes.append("%d model baru" % len(new_models))
        if not same_endpoint:
            changes.append("endpoint/key diperbarui")
        if name_changed:
            changes.append("nama diperbarui")
        if reenabled:
            changes.append("diaktifkan kembali")
        message = "Provider '%s' sudah ada dan diperbarui (%s)." % (pid, ", ".join(changes))
    return {
        "ok": True,
        "status": status,
        "message": message,
        "provider": pid,
        "provider_name": entry.get("name") or pid,
        "models": list(entry.get("models", {})),
        "added": new_models,
        "created": created,
        "path": path,
        "backup": backup,
    }


# --------------------------------------------------------------------------- #
# HTTP server
# --------------------------------------------------------------------------- #

def api_clean(payload):
    raw_host = as_text(payload.get("host"))
    raw_key = as_text(payload.get("key"))
    raw_models = as_text(payload.get("models"))
    blob = "\n".join((raw_host, raw_key, raw_models))
    # Kolom yang kosong diisi dari isi konfigurasi mentah di kolom mana pun.
    host = clean_host(raw_host) or clean_host(blob)
    key = clean_key(raw_key) or clean_key(blob)
    models = clean_models(raw_models) or clean_models(blob)
    pid = clean_pid(payload.get("provider_id") or "") or derive_pid(host)
    notes = []
    if raw_host.strip() and raw_host.strip() != host:
        notes.append("Host dinormalisasi")
    if raw_key.strip() and raw_key.strip() != key:
        notes.append("API key dibersihkan")
    raw_count = len([x for x in re.split(r"[\s,;]+", raw_models) if x.strip()])
    if raw_count and raw_count != len(models):
        notes.append("Model duplikat/kosong dibuang")
    return {
        "host": host,
        "key": key,
        "models": models,
        "provider_id": pid,
        "provider_name": derive_pname(pid),
        "notes": notes,
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "ProviderInstaller/1.0"

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            try:
                with open(HTML_PATH, encoding="utf-8") as fh:
                    html = fh.read()
            except OSError as exc:
                self._send(500, json.dumps({"error": "index.html tidak ditemukan: %s" % exc}))
                return
            html = html.replace("__DEFAULT_CONFIG__", json.dumps(self.server.default_config))
            self._send(200, html, "text/html; charset=utf-8")
        elif path == "/api/configs":
            self._send(200, json.dumps({"configs": find_configs()}, ensure_ascii=False))
        else:
            self._send(404, json.dumps({"error": "not found"}))

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            payload = {}
        try:
            if self.path == "/api/clean":
                result = api_clean(payload)
            elif self.path == "/api/check-host":
                result = check_host(clean_host(payload.get("host", "")), clean_key(payload.get("key", "")))
            elif self.path == "/api/check-model":
                result = check_model(
                    clean_host(payload.get("host", "")),
                    clean_key(payload.get("key", "")),
                    (payload.get("model") or "").strip(),
                    payload.get("known"),
                )
            elif self.path == "/api/install":
                result = install_provider(
                    payload.get("config_path") or self.server.default_config,
                    clean_pid(payload.get("provider_id") or ""),
                    (payload.get("provider_name") or "").strip(),
                    clean_host(payload.get("host", "")),
                    clean_key(payload.get("key", "")),
                    clean_models(payload.get("models", "")),
                )
            else:
                self._send(404, json.dumps({"ok": False, "message": "not found"}))
                return
        except Exception as exc:  # jangan sampai server mati karena satu request
            self._send(500, json.dumps({"ok": False, "message": "internal error: %s" % exc}))
            return
        self._send(200, json.dumps(result, ensure_ascii=False))

    def log_message(self, fmt, *args):
        pass


LOCK_PATH = os.path.join(tempfile.gettempdir(), "opencode-provider-installer.lock")
PORT_PATH = os.path.join(tempfile.gettempdir(), "opencode-provider-installer.port")
LOG_PATH = os.path.join(tempfile.gettempdir(), "opencode-provider-installer.log")


def log(message):
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write("[%s] %s\n" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), message))
    except OSError:
        pass


class InstanceLock:
    """Kunci eksklusif antar-proses supaya hanya satu instance yang berjalan."""

    def __init__(self):
        self.fh = None

    def acquire(self):
        self.fh = open(LOCK_PATH, "a+")
        try:
            if os.name == "nt":
                import msvcrt
                # Lock di offset jauh, supaya isi file (port) tetap bisa dibaca proses lain.
                self.fh.seek(1024)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            self.fh.close()
            self.fh = None
            return False

    def wait_port(self, seconds=8.0):
        """Baca port instance yang sedang berjalan (tunggu bila masih starting)."""
        deadline = time.time() + seconds
        while time.time() < deadline:
            try:
                with open(PORT_PATH, encoding="utf-8") as fh:
                    data = fh.read().strip()
                if data:
                    return int(data)
            except (OSError, ValueError):
                pass
            time.sleep(0.2)
        return None

    def write_port(self, port):
        try:
            with open(PORT_PATH, "w", encoding="utf-8") as fh:
                fh.write(str(port))
        except OSError:
            pass

    def release(self):
        if not self.fh:
            return
        try:
            if os.name == "nt":
                import msvcrt
                self.fh.seek(1024)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        self.fh.close()
        self.fh = None
        try:
            os.remove(PORT_PATH)
        except OSError:
            pass


def open_app_window(url):
    """Buka UI di jendela app-mode Edge/Chrome (tanpa address bar). False bila gagal."""
    if os.name != "nt":
        return False
    import subprocess

    candidates = [
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
    ]
    for exe in candidates:
        if os.path.isfile(exe):
            subprocess.Popen([exe, "--app=" + url, "--window-size=1000,920"])
            return True
    return False


def run_native_window(url):
    """Buka UI di jendela desktop native lewat pywebview (WebView2 di Windows)."""
    try:
        import webview
    except ImportError:
        return False
    try:
        webview.create_window("OpenCode Provider Installer", url, width=1000, height=900)
        webview.start()
        return True
    except Exception as exc:
        print("Jendela native gagal dibuka (%s) - memakai browser." % exc)
        webbrowser.open(url)
        return True


def run_tray(url):
    """Tampilkan ikon system tray. True bila tray berjalan sampai user memilih Keluar."""
    try:
        import pystray
        from PIL import Image, ImageDraw
    except ImportError:
        print("System tray tidak tersedia (pystray/Pillow belum terpasang). Lanjut mode biasa.")
        return False

    size = 64
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle([2, 2, size - 3, size - 3], radius=14, fill=(18, 21, 28, 255), outline=(90, 100, 120, 255), width=2)
    draw.rectangle([18, 12, 46, 52], outline=(232, 235, 242, 255), width=4)
    draw.rectangle([24, 30, 40, 46], fill=(79, 140, 255, 255))

    icon = pystray.Icon(
        "opencode-provider-installer",
        image,
        "OpenCode Provider Installer",
        menu=pystray.Menu(
            pystray.MenuItem("Buka UI", lambda icon, item: webbrowser.open(url), default=True),
            pystray.MenuItem("Keluar", lambda icon, item: icon.stop()),
        ),
    )

    def setup(icon):
        icon.visible = True
        log("tray icon tampil di %s" % url)
        try:
            icon.notify("Berjalan di system tray. Klik ikon untuk membuka UI.", "OpenCode Provider Installer")
        except Exception:
            pass

    icon.run(setup)
    return True


def main():
    parser = argparse.ArgumentParser(description="OpenCode custom provider installer (UI web lokal).")
    parser.add_argument("--port", type=int, default=8765, help="port awal (default 8765)")
    parser.add_argument("--no-browser", action="store_true", help="jangan buka browser otomatis")
    parser.add_argument("--app", action="store_true", help="buka UI sebagai jendela aplikasi (tanpa address bar)")
    parser.add_argument("--native", action="store_true", help="buka UI di jendela desktop native (butuh pywebview)")
    parser.add_argument("--tray", action="store_true", help="jalankan di system tray (default aktif untuk exe Windows)")
    parser.add_argument("--no-tray", action="store_true", help="matikan system tray")
    parser.add_argument("--config", default=None, help="path opencode.json tujuan (default: cari otomatis)")
    args = parser.parse_args()

    config_path = args.config
    if not config_path:
        found = find_configs()
        config_path = found[0]["path"] if found else DEFAULT_CONFIG

    lock = InstanceLock()
    if not lock.acquire():
        existing = lock.wait_port()
        if existing:
            url = "http://127.0.0.1:%d/" % existing
            log("instance sudah berjalan di %s" % url)
            print("Instance sudah berjalan di %s - membuka UI yang ada." % url)
            if args.native and run_native_window(url):
                pass
            elif not args.no_browser:
                if not (args.app and open_app_window(url)):
                    webbrowser.open(url)
        else:
            log("instance lain berjalan, port belum diketahui")
            print("Instance lain sedang berjalan - tidak memulai server baru.")
        return

    httpd = None
    for candidate in range(args.port, args.port + 20):
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", candidate), Handler)
            port = candidate
            break
        except OSError:
            continue
    if httpd is None:
        print("Tidak ada port kosong di %d-%d." % (args.port, args.port + 19))
        sys.exit(1)

    lock.write_port(port)
    httpd.default_config = config_path
    url = "http://127.0.0.1:%d/" % port
    log("server berjalan di %s (config: %s)" % (url, config_path))
    print("OpenCode Provider Installer: %s" % url)
    print("Config tujuan: %s" % config_path)

    use_native = args.native
    if use_native:
        try:
            import webview  # noqa: F401
        except ImportError:
            print("pywebview tidak tersedia (pip install pywebview). Lanjut mode biasa.")
            use_native = False

    if use_native:
        server_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        server_thread.start()
        try:
            run_native_window(url)
        finally:
            httpd.shutdown()
            httpd.server_close()
            lock.release()
        return

    use_tray = not args.no_tray and (
        args.tray or (getattr(sys, "frozen", False) and os.name == "nt")
    )
    if use_tray:
        try:
            import pystray  # noqa: F401
            import PIL  # noqa: F401
        except ImportError:
            print("System tray tidak tersedia (pystray/Pillow belum terpasang). Lanjut mode biasa.")
            use_tray = False

    if use_tray:
        server_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        server_thread.start()
        print("Berjalan di system tray - buka ikonnya untuk 'Buka UI' atau 'Keluar'.")
        try:
            run_tray(url)
        finally:
            httpd.shutdown()
            httpd.server_close()
            lock.release()
        return

    print("Tekan Ctrl+C untuk berhenti.")
    if not args.no_browser:
        if args.app and open_app_window(url):
            pass  # sudah dibuka sebagai jendela aplikasi
        else:
            threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nBerhenti.")
    finally:
        httpd.server_close()
        lock.release()


if __name__ == "__main__":
    log("mulai: %s" % " ".join(sys.argv))
    try:
        main()
    except Exception:
        import traceback
        log("FATAL\n" + traceback.format_exc())
        raise
    finally:
        log("selesai")
