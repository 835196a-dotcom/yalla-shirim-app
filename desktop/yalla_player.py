"""יאללה נגן – voice music player for the music files on this computer.

Runs a small local web server (only reachable from this computer), opens a
window in Chrome/Edge, scans the drives for music files, and plays the song
you ask for by voice or by typing.
"""
import ctypes
import json
import mimetypes
import os
import random
import shutil
import socket
import string
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import matcher
from voice import Voice

try:
    import mutagen
except ImportError:
    mutagen = None

APP_NAME = "YallaPlayer"
VERSION = "3"  # bump on every release: a newer copy replaces an older one that is still running
PORT = 47821  # fixed, so the microphone permission is remembered
AUDIO_EXT = {".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".oga", ".opus", ".wma", ".mp4a"}
BROWSER_PLAYABLE = {".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".oga", ".opus", ".mp4a"}
SKIP_DIRS = {
    "windows", "program files", "program files (x86)", "programdata", "appdata", "$recycle.bin",
    "system volume information", "recovery", "msocache", "node_modules", ".git", "$windows.~bt",
    "$windows.~ws", "windowsapps", "perflogs", "config.msi", "intel", "amd", "nvidia",
}
MIN_SIZE = 200 * 1024  # skip tiny sound effects / notification sounds
CLOUD_ATTRS = 0x400000 | 0x40000 | 0x1000  # RECALL_ON_DATA_ACCESS | RECALL_ON_OPEN | OFFLINE
CLOUD_NAMES = ("google drive", "my drive", "האחסון שלי", "onedrive", "dropbox")


def cloud_roots():
    """Folders/drives whose files may live only in the cloud: we list them but never open them while scanning."""
    roots = []
    home = os.path.expanduser("~")
    try:
        for name in os.listdir(home):
            if any(c in name.lower() for c in CLOUD_NAMES):
                roots.append(os.path.normcase(os.path.join(home, name)))
    except OSError:
        pass
    if os.name == "nt":
        buf = ctypes.create_unicode_buffer(261)
        for letter in string.ascii_uppercase:
            root = letter + ":\\"
            try:
                if os.path.exists(root) and ctypes.windll.kernel32.GetVolumeInformationW(
                        root, buf, 261, None, None, None, None, 0):
                    if any(c in buf.value.lower() for c in CLOUD_NAMES):
                        roots.append(os.path.normcase(root))
            except Exception:
                pass
    return roots


def data_dir():
    base = os.environ.get("APPDATA") or os.path.expanduser("~/.config")
    d = os.path.join(base, APP_NAME)
    os.makedirs(d, exist_ok=True)
    return d


INDEX_FILE = os.path.join(data_dir(), "library.json")
SETTINGS_FILE = os.path.join(data_dir(), "settings.json")


def resource(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


# ----------------------------------------------------------------------------- settings

def load_settings():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            s = json.load(f)
    except Exception:
        s = {}
    s.setdefault("extra_folders", [])
    s.setdefault("excluded_folders", [])
    s.setdefault("scan_all_drives", True)
    s.setdefault("voice_engine", "fast")
    return s


def save_settings(s):
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)


# ----------------------------------------------------------------------------- library

class Library:
    def __init__(self):
        self.lock = threading.Lock()
        self.tracks = []          # list of dicts
        self.by_id = {}
        self.path_ids = {}        # stable id per file, so a search result keeps pointing at the same song
        self.scanning = False
        self.scan_progress = ""
        self.last_scan = None
        self.load()

    def load(self):
        try:
            with open(INDEX_FILE, encoding="utf-8") as f:
                data = json.load(f)
            self._set(data.get("tracks", []))
            self.last_scan = data.get("last_scan")
        except Exception:
            pass

    def _set(self, tracks):
        for t in tracks:
            if "_p" not in t:
                t["_p"] = matcher.prepare(t)
        for t in tracks:
            t["id"] = self.path_ids.setdefault(t["path"], len(self.path_ids))
        with self.lock:
            self.tracks = tracks
            self.by_id = {t["id"]: t for t in tracks}

    def save(self):
        clean = [{k: v for k, v in t.items() if k not in ("_p", "id")} for t in self.tracks]
        tmp = INDEX_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"last_scan": self.last_scan, "tracks": clean}, f, ensure_ascii=False)
        os.replace(tmp, INDEX_FILE)

    # --- scanning -----------------------------------------------------------

    @staticmethod
    def roots(settings):
        """Folders to scan, fastest first: the user's own folders, then local drives, then cloud drives."""
        home = os.path.expanduser("~")
        clouds = cloud_roots()
        is_cloud = lambda p: any(os.path.normcase(p).startswith(c) for c in clouds)  # noqa: E731
        first = [os.path.join(home, n) for n in ("Music", "Desktop", "Downloads", "Documents", "Videos")]
        first += [f for f in settings.get("extra_folders", [])]
        others = []
        try:
            others += [os.path.join(home, n) for n in sorted(os.listdir(home))]
        except OSError:
            pass
        if settings.get("scan_all_drives", True):
            if os.name == "nt":
                for letter in string.ascii_uppercase:
                    root = letter + ":\\"
                    try:
                        kind = ctypes.windll.kernel32.GetDriveTypeW(root)
                    except Exception:
                        kind = 0
                    if kind in (2, 3) and os.path.exists(root):  # removable, fixed
                        others.append(root)
        candidates = [r for r in first if os.path.isdir(r)]
        candidates += [r for r in others if os.path.isdir(r) and not is_cloud(r)]
        candidates += [r for r in others if os.path.isdir(r) and is_cloud(r)]
        out = []
        for r in candidates:
            n = os.path.normcase(os.path.abspath(r))
            if not any(n == o for o, _ in out):
                out.append((n, r))
        return [r for _, r in out]

    def scan(self):
        if self.scanning:
            return
        self.scanning = True
        threading.Thread(target=self._scan, daemon=True).start()

    def _walk(self, root, excluded, seen_dirs):
        """Fast recursive listing with os.scandir (on Windows the file size/date come free with the listing)."""
        stack = [root]
        while stack:
            d = stack.pop()
            nd = os.path.normcase(os.path.abspath(d))
            if nd in seen_dirs:
                continue
            seen_dirs.add(nd)
            self.scan_progress = d
            try:
                entries = list(os.scandir(d))
            except OSError:
                continue
            subdirs = []
            for e in entries:
                try:
                    if e.is_dir(follow_symlinks=False):
                        name = e.name
                        if name.lower() in SKIP_DIRS or name.startswith((".", "$")):
                            continue
                        if any(os.path.normcase(e.path).startswith(x) for x in excluded):
                            continue
                        subdirs.append(e.path)
                    elif os.path.splitext(e.name)[1].lower() in AUDIO_EXT:
                        yield e
                except OSError:
                    continue
            stack.extend(reversed(sorted(subdirs)))

    def _scan(self):
        try:
            settings = load_settings()
            excluded = [os.path.normcase(e) for e in settings.get("excluded_folders", [])]
            old = {t["path"]: t for t in self.tracks}
            clouds = cloud_roots()
            found, seen_paths, seen_dirs = [], set(), set()
            last_publish = last_save = time.time()

            def publish(final=False):
                # songs found so far + songs from the previous scan not reached yet
                rest = [] if final else [t for p, t in old.items() if p not in seen_paths]
                self._set(found + rest)

            for root in self.roots(settings):
                for e in self._walk(root, excluded, seen_dirs):
                    path = e.path
                    if path in seen_paths:
                        continue
                    try:
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if st.st_size < MIN_SIZE:
                        continue
                    seen_paths.add(path)
                    prev = old.get(path)
                    if prev and prev.get("mtime") == int(st.st_mtime) and prev.get("size") == st.st_size:
                        t = {k: v for k, v in prev.items() if k != "id"}
                    else:
                        in_cloud = (getattr(st, "st_file_attributes", 0) & CLOUD_ATTRS) or \
                            any(os.path.normcase(path).startswith(c) for c in clouds)
                        t = read_track(path, st, read_tags=not in_cloud)
                    t["_p"] = t.get("_p") or matcher.prepare(t)
                    found.append(t)
                    now = time.time()
                    if now - last_publish > 2:      # songs become searchable while the scan runs
                        publish()
                        last_publish = now
                    if now - last_save > 30:
                        self.save()
                        last_save = now
            found.sort(key=lambda t: (t.get("artist", ""), t.get("title", "")))
            self.last_scan = time.time()
            publish(final=True)
            self.save()
        finally:
            self.scanning = False
            self.scan_progress = ""


def _tag(tags, *keys):
    for k in keys:
        try:
            v = tags.get(k)
        except Exception:
            v = None
        if v:
            if isinstance(v, (list, tuple)):
                v = v[0]
            v = str(v).strip()
            if v:
                return v
    return ""


def read_track(path, st, read_tags=True):
    name = os.path.splitext(os.path.basename(path))[0]
    parent = os.path.basename(os.path.dirname(path))
    grand = os.path.basename(os.path.dirname(os.path.dirname(path)))
    title = artist = album = ""
    if mutagen is not None and read_tags:
        try:
            f = mutagen.File(path, easy=True)
            if f is not None and f.tags is not None:
                title = _tag(f.tags, "title")
                artist = _tag(f.tags, "artist", "albumartist", "performer")
                album = _tag(f.tags, "album")
        except Exception:
            pass
    # Fall back to the file name: "Artist - Title" is the most common pattern
    if not title:
        if " - " in name:
            left, right = name.split(" - ", 1)
            title = right.strip()
            if not artist and not left.strip().isdigit():  # "02 - title" is a track number
                artist = left.strip()
        else:
            title = name
    if not artist:
        artist = parent if parent and parent.lower() not in ("music", "מוזיקה", "downloads", "desktop") else ""
    return {
        "path": path,
        "title": title,
        "artist": artist,
        "album": album or parent,
        "folders": f"{grand} {parent} {name}",
        "size": st.st_size,
        "mtime": int(st.st_mtime),
    }


LIB = Library()
VOICE = Voice(data_dir())
LAST_PING = [time.time()]


def artist_hints():
    """Names of the most common artists, to help the recogniser spell them."""
    counts = {}
    for t in LIB.tracks:
        a = (t.get("artist") or "").strip()
        if a and not a.isdigit():
            counts[a] = counts.get(a, 0) + 1
    top = sorted(counts, key=lambda a: -counts[a])[:30]
    return ("שירים של " + ", ".join(top) + ".") if top else ""


def public(t, s=None):
    ext = os.path.splitext(t["path"])[1].lower()
    d = {"id": t["id"], "title": t.get("title", ""), "artist": t.get("artist", ""),
         "album": t.get("album", ""), "path": t["path"], "playable": ext in BROWSER_PLAYABLE}
    if s is not None:
        d["score"] = round(s)
    return d


# ----------------------------------------------------------------------------- web server

STATIC_TYPES = {".js": "text/javascript", ".mjs": "text/javascript", ".wasm": "application/wasm",
                ".json": "application/json", ".onnx": "application/octet-stream"}


def safe_join(base, rel):
    rel = rel.lstrip("/").replace("\\", "/")
    if not rel or any(part in ("..", "") for part in rel.split("/")):
        return None
    path = os.path.realpath(os.path.join(base, *rel.split("/")))
    if not path.startswith(os.path.realpath(base) + os.sep):
        return None
    return path


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def end_headers(self):
        # cross-origin isolation, so the in-window speech model can use several CPU threads
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Embedder-Policy", "require-corp")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        super().end_headers()

    def _static(self, base, rel, cache=True):
        path = safe_join(base, rel)
        if not path or not os.path.isfile(path):
            return self._json({"error": "not found"}, 404)
        ext = os.path.splitext(path)[1].lower()
        size = os.path.getsize(path)
        self.send_response(200)
        self.send_header("Content-Type", STATIC_TYPES.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(size))
        if cache:
            self.send_header("Cache-Control", "max-age=86400")
        self.end_headers()
        with open(path, "rb") as f:
            shutil.copyfileobj(f, self.wfile, 1024 * 1024)

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return {}

    def _local_only(self):
        # Refuse requests that come from other web sites (DNS-rebinding / CSRF protection)
        host = (self.headers.get("Host") or "").split(":")[0]
        origin = self.headers.get("Origin")
        if host not in ("127.0.0.1", "localhost"):
            return False
        if origin and not origin.startswith(("http://127.0.0.1:", "http://localhost:")):
            return False
        return True

    def do_GET(self):
        LAST_PING[0] = time.time()
        if not self._local_only():
            return self._json({"error": "forbidden"}, 403)
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path in ("/", "/index.html"):
            with open(resource("ui.html"), "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif u.path == "/api/status":
            LAST_PING[0] = time.time()
            s = load_settings()
            self._json({"count": len(LIB.tracks), "scanning": LIB.scanning, "progress": LIB.scan_progress,
                        "last_scan": LIB.last_scan, "settings": s})
        elif u.path == "/api/search":
            alts = q.get("q", [])
            mode, results = matcher.search(alts, LIB.tracks)
            self._json({"mode": mode, "results": [public(t, s) for s, t in results]})
        elif u.path == "/api/version":
            self._json({"version": VERSION})
        elif u.path == "/api/voice":
            self._json(VOICE.status(load_settings().get("voice_engine", "fast")))
        elif u.path.startswith("/vendor/"):
            self._static(resource("vendor"), u.path[len("/vendor/"):])
        elif u.path.startswith("/models/"):
            self._static(VOICE.models_dir, u.path[len("/models/"):])
        elif u.path == "/api/random":
            tracks = random.sample(LIB.tracks, min(50, len(LIB.tracks)))
            self._json({"mode": "artist", "results": [public(t) for t in tracks]})
        elif u.path.startswith("/api/file/"):
            self._send_file(u.path.rsplit("/", 1)[-1])
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        LAST_PING[0] = time.time()
        if not self._local_only():
            return self._json({"error": "forbidden"}, 403)
        u = urlparse(self.path)
        if u.path == "/api/scan":
            LIB.scan()
            self._json({"ok": True})
        elif u.path == "/api/voice/download":
            engine = self._body().get("engine") or load_settings().get("voice_engine", "fast")
            VOICE.download(engine)
            self._json(VOICE.status(engine))
        elif u.path == "/api/transcribe":
            n = int(self.headers.get("Content-Length") or 0)
            audio = self.rfile.read(n) if 0 < n < 20 * 1024 * 1024 else b""
            try:
                text, secs = VOICE.transcribe(audio, artist_hints())
                self._json({"text": text, "seconds": secs})
            except Exception as e:  # noqa
                self._json({"error": str(e)}, 500)
        elif u.path.startswith("/api/open/"):
            t = LIB.by_id.get(int(u.path.rsplit("/", 1)[-1]))
            if t and os.path.exists(t["path"]):
                open_with_default(t["path"])
                self._json({"ok": True})
            else:
                self._json({"error": "missing"}, 404)
        elif u.path.startswith("/api/show/"):
            t = LIB.by_id.get(int(u.path.rsplit("/", 1)[-1]))
            if t and os.name == "nt":
                subprocess.Popen(["explorer", "/select,", t["path"]])
            self._json({"ok": True})
        elif u.path == "/api/settings":
            b = self._body()
            s = load_settings()
            for key in ("extra_folders", "excluded_folders"):
                if isinstance(b.get(key), list):
                    s[key] = [str(x).strip().strip('"') for x in b[key] if str(x).strip()]
            if b.get("voice_engine") in ("fast", "accurate"):
                s["voice_engine"] = b["voice_engine"]
                if s["voice_engine"] == "accurate":
                    VOICE.preload()
            if isinstance(b.get("scan_all_drives"), bool):
                s["scan_all_drives"] = b["scan_all_drives"]
            save_settings(s)
            self._json({"ok": True, "settings": s})
        elif u.path == "/api/quit":
            self._json({"ok": True})
            threading.Thread(target=lambda: (time.sleep(0.3), os._exit(0)), daemon=True).start()
        else:
            self._json({"error": "not found"}, 404)

    def _send_file(self, tid):
        try:
            t = LIB.by_id.get(int(tid))
        except ValueError:
            t = None
        if not t or not os.path.exists(t["path"]):
            return self._json({"error": "missing"}, 404)
        path = t["path"]
        size = os.path.getsize(path)
        ctype = mimetypes.guess_type(path)[0] or "audio/mpeg"
        if path.lower().endswith((".m4a", ".mp4a", ".aac")):
            ctype = "audio/mp4"
        start, end = 0, size - 1
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes="):
            a, _, b = rng[6:].split(",")[0].partition("-")
            try:
                if a:
                    start = int(a)
                    end = int(b) if b else size - 1
                else:
                    start = max(0, size - int(b))
            except ValueError:
                start, end = 0, size - 1
            end = min(end, size - 1)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        length = end - start + 1
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        self.end_headers()
        try:
            with open(path, "rb") as f:
                f.seek(start)
                left = length
                while left > 0:
                    chunk = f.read(min(256 * 1024, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (ConnectionError, OSError):
            pass


def open_with_default(path):
    if os.name == "nt":
        os.startfile(path)  # noqa
    else:
        subprocess.Popen(["xdg-open", path])


# ----------------------------------------------------------------------------- window

def find_browser():
    if os.name != "nt":
        return shutil.which("google-chrome") or shutil.which("chromium")
    cands = []
    for env in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            cands.append(os.path.join(base, "Google", "Chrome", "Application", "chrome.exe"))
    for env in ("PROGRAMFILES(X86)", "PROGRAMFILES"):
        base = os.environ.get(env)
        if base:
            cands.append(os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"))
    for c in cands:
        if os.path.exists(c):
            return c
    return None


def open_window(url):
    b = find_browser()
    if b:
        subprocess.Popen([b, f"--app={url}", "--window-size=900,820"])
    else:
        webbrowser.open(url)


def port_in_use():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def running_version():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/version", timeout=3) as r:
            return json.loads(r.read()).get("version")
    except Exception:
        return None


def watchdog():
    # Quit when the window has been closed for a while (the page pings every 10 s)
    while True:
        time.sleep(15)
        if time.time() - LAST_PING[0] > 90:
            os._exit(0)


def main():
    url = f"http://127.0.0.1:{PORT}/"
    if port_in_use():
        if running_version() == VERSION:  # already running: just show the window again
            open_window(url)
            return
        # an older copy is still running: close it and take over
        try:
            req = urllib.request.Request(url + "api/quit", data=b"", method="POST")
            urllib.request.urlopen(req, timeout=3).read()
        except Exception:
            pass
        for _ in range(30):
            if not port_in_use():
                break
            time.sleep(0.3)
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    if not LIB.tracks:
        LIB.scan()
    if load_settings().get("voice_engine") == "accurate":
        VOICE.preload()
    threading.Thread(target=watchdog, daemon=True).start()
    if "--no-window" not in sys.argv:
        open_window(url)
    server.serve_forever()


if __name__ == "__main__":
    main()
