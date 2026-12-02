"""Offline Hebrew speech recognition.

Uses ivrit.ai's Hebrew Whisper model (faster-whisper / CTranslate2) running on
this computer. The model is downloaded once (needs internet that one time);
after that recognition works with no internet at all.
"""
import json
import os
import shutil
import tempfile
import threading
import time
import urllib.request

MODEL_REPO = os.environ.get("YP_MODEL", "ivrit-ai/whisper-large-v3-turbo-ct2")
HF = "https://huggingface.co"


class Voice:
    def __init__(self, data_dir):
        self.dir = os.path.join(data_dir, "model", MODEL_REPO.replace("/", "__"))
        self.lock = threading.Lock()
        self.model = None
        self.loading = False
        self.downloading = False
        self.done_bytes = 0
        self.total_bytes = 0
        self.error = ""

    # ------------------------------------------------------------------ state
    def ready(self):
        return os.path.exists(os.path.join(self.dir, ".complete"))

    def status(self):
        return {
            "ready": self.ready(),
            "loaded": self.model is not None,
            "loading": self.loading,
            "downloading": self.downloading,
            "done": self.done_bytes,
            "total": self.total_bytes,
            "error": self.error,
        }

    # --------------------------------------------------------------- download
    def download(self):
        if self.downloading or self.ready():
            return
        self.downloading = True
        self.error = ""
        threading.Thread(target=self._download, daemon=True).start()

    def _download(self):
        try:
            with urllib.request.urlopen(f"{HF}/api/models/{MODEL_REPO}?blobs=true", timeout=30) as r:
                info = json.loads(r.read().decode("utf-8"))
            files = [(s["rfilename"], s.get("size") or 0) for s in info.get("siblings", [])
                     if not s["rfilename"].startswith(".") and not s["rfilename"].lower().endswith((".md", ".gitattributes"))]
            self.total_bytes = sum(size for _, size in files)
            self.done_bytes = 0
            tmp = self.dir + ".part"
            os.makedirs(tmp, exist_ok=True)
            for name, size in files:
                dest = os.path.join(tmp, name)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                if size and os.path.exists(dest) and os.path.getsize(dest) == size:
                    self.done_bytes += size  # resumed after an interrupted download
                    continue
                req = urllib.request.Request(f"{HF}/{MODEL_REPO}/resolve/main/{name}",
                                             headers={"User-Agent": "YallaPlayer"})
                with urllib.request.urlopen(req, timeout=60) as r, open(dest + ".dl", "wb") as f:
                    while True:
                        chunk = r.read(1024 * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
                        self.done_bytes += len(chunk)
                os.replace(dest + ".dl", dest)
            if os.path.exists(self.dir):
                shutil.rmtree(self.dir, ignore_errors=True)
            os.replace(tmp, self.dir)
            open(os.path.join(self.dir, ".complete"), "w").close()
            self.preload()
        except Exception as e:  # noqa
            self.error = f"ההורדה נכשלה: {e}. אפשר לנסות שוב – היא תמשיך מאיפה שעצרה."
        finally:
            self.downloading = False

    # ------------------------------------------------------------------ model
    def preload(self):
        if self.ready() and self.model is None and not self.loading:
            threading.Thread(target=self._load, daemon=True).start()

    def _load(self):
        with self.lock:
            if self.model is not None:
                return
            self.loading = True
            try:
                from faster_whisper import WhisperModel
                threads = max(1, (os.cpu_count() or 4) - 1)
                self.model = WhisperModel(self.dir, device="cpu", compute_type="int8", cpu_threads=threads)
            except Exception as e:  # noqa
                self.error = f"טעינת מנוע הזיהוי נכשלה: {e}"
            finally:
                self.loading = False

    def transcribe(self, audio_bytes, hints=""):
        if not self.ready():
            raise RuntimeError("מנוע הזיהוי הקולי עוד לא הורד")
        if self.model is None:
            self._load()
        if self.model is None:
            raise RuntimeError(self.error or "מנוע הזיהוי לא נטען")
        fd, path = tempfile.mkstemp(suffix=".webm")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(audio_bytes)
            t0 = time.time()
            segments, _ = self.model.transcribe(
                path,
                language="he",
                beam_size=1,  # greedy: about twice as fast, fine for short requests
                condition_on_previous_text=False,
                initial_prompt=hints or None,
                without_timestamps=True,
            )
            text = " ".join(s.text.strip() for s in segments).strip()
            return text, round(time.time() - t0, 2)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
