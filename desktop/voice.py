"""Offline Hebrew speech recognition – two engines, both downloaded once:

* fast (default): Ozen-v1, a small Hebrew model distilled from ivrit.ai's Whisper
  (Apache-2.0). Runs inside the app window with transformers.js.
* accurate: ivrit.ai's Hebrew Whisper large-v3-turbo, run here with
  faster-whisper. Better on hard names, but several seconds per request.

After the one-time download neither needs the internet.
"""
import json
import os
import shutil
import tempfile
import threading
import time
import urllib.request

HF = "https://huggingface.co"

FAST_REPO = "itayinbar/Ozen-v1"
ACCURATE_REPO = os.environ.get("YP_MODEL", "ivrit-ai/whisper-large-v3-turbo-ct2")


def _fast_files(name):
    if name.startswith("onnx/"):
        return name in ("onnx/encoder_model.onnx", "onnx/decoder_model_merged.onnx")
    return name.endswith(".json")


def _all_files(name):
    return not name.lower().endswith((".md", ".gitattributes"))


class Download:
    """Downloads a Hugging Face repo once, resumable, with progress."""

    def __init__(self, repo, dest, include):
        self.repo, self.dir, self.include = repo, dest, include
        self.downloading = False
        self.done = self.total = 0
        self.error = ""

    def ready(self):
        return os.path.exists(os.path.join(self.dir, ".complete"))

    def status(self):
        return {"ready": self.ready(), "downloading": self.downloading,
                "done": self.done, "total": self.total, "error": self.error}

    def start(self, on_done=None):
        if self.downloading or self.ready():
            return
        self.downloading, self.error = True, ""
        threading.Thread(target=self._run, args=(on_done,), daemon=True).start()

    def _run(self, on_done):
        try:
            with urllib.request.urlopen(f"{HF}/api/models/{self.repo}?blobs=true", timeout=30) as r:
                info = json.loads(r.read().decode("utf-8"))
            files = [(s["rfilename"], s.get("size") or 0) for s in info.get("siblings", [])
                     if not s["rfilename"].startswith(".") and self.include(s["rfilename"])]
            self.total, self.done = sum(sz for _, sz in files), 0
            tmp = self.dir + ".part"
            os.makedirs(tmp, exist_ok=True)
            for name, size in files:
                dest = os.path.join(tmp, *name.split("/"))
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                if size and os.path.exists(dest) and os.path.getsize(dest) == size:
                    self.done += size  # resumed
                    continue
                req = urllib.request.Request(f"{HF}/{self.repo}/resolve/main/{name}",
                                             headers={"User-Agent": "YallaPlayer"})
                with urllib.request.urlopen(req, timeout=60) as r, open(dest + ".dl", "wb") as f:
                    while True:
                        chunk = r.read(1024 * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
                        self.done += len(chunk)
                os.replace(dest + ".dl", dest)
            if os.path.exists(self.dir):
                shutil.rmtree(self.dir, ignore_errors=True)
            os.makedirs(os.path.dirname(self.dir), exist_ok=True)
            os.replace(tmp, self.dir)
            open(os.path.join(self.dir, ".complete"), "w").close()
            if on_done:
                on_done()
        except Exception as e:  # noqa
            self.error = f"ההורדה נכשלה ({e}). אפשר לנסות שוב – היא תמשיך מאיפה שעצרה."
        finally:
            self.downloading = False


class Voice:
    def __init__(self, data_dir):
        self.models_dir = os.path.join(data_dir, "models")
        self.fast = Download(FAST_REPO, os.path.join(self.models_dir, *FAST_REPO.split("/")), _fast_files)
        self.accurate = Download(ACCURATE_REPO, os.path.join(self.models_dir, *ACCURATE_REPO.split("/")),
                                 _all_files)
        self.lock = threading.Lock()
        self.model = None
        self.loading = False
        self.load_error = ""

    def status(self, engine):
        a = self.accurate.status()
        a.update(loaded=self.model is not None, loading=self.loading)
        if self.load_error:
            a["error"] = self.load_error
        return {"engine": engine, "fast_repo": FAST_REPO, "fast": self.fast.status(), "accurate": a}

    def download(self, engine):
        if engine == "accurate":
            self.accurate.start(on_done=self.preload)
        else:
            self.fast.start()

    # ------------------------------------------------------- accurate engine
    def preload(self):
        if self.accurate.ready() and self.model is None and not self.loading:
            threading.Thread(target=self._load, daemon=True).start()

    def _load(self):
        with self.lock:
            if self.model is not None:
                return
            self.loading = True
            try:
                from faster_whisper import WhisperModel
                threads = max(1, (os.cpu_count() or 4) - 1)
                self.model = WhisperModel(self.accurate.dir, device="cpu", compute_type="int8",
                                          cpu_threads=threads)
                self.load_error = ""
            except Exception as e:  # noqa
                self.load_error = f"טעינת מנוע הזיהוי נכשלה: {e}"
            finally:
                self.loading = False

    def transcribe(self, audio_bytes, hints=""):
        if not self.accurate.ready():
            raise RuntimeError("מנוע הזיהוי המדויק עוד לא הורד")
        if self.model is None:
            self._load()
        if self.model is None:
            raise RuntimeError(self.load_error or "מנוע הזיהוי לא נטען")
        fd, path = tempfile.mkstemp(suffix=".webm")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(audio_bytes)
            t0 = time.time()
            segments, _ = self.model.transcribe(
                path, language="he", beam_size=1, condition_on_previous_text=False,
                initial_prompt=hints or None, without_timestamps=True)
            text = " ".join(s.text.strip() for s in segments).strip()
            return text, round(time.time() - t0, 2)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
