"""CI check: download a small model through the app, record-like webm upload, transcribe."""
import json
import sys
import time
import urllib.error
import urllib.request

import av

B = "http://127.0.0.1:47821"


def post(path, data=b"", ctype="application/octet-stream"):
    req = urllib.request.Request(B + path, data=data, method="POST", headers={"Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read() or b"{}") | {"http": e.code}


def get(path):
    with urllib.request.urlopen(B + path, timeout=30) as r:
        return json.loads(r.read())


# 1) model download through the app
post("/api/voice/download", json.dumps({"engine": "accurate"}).encode(), "application/json")
for _ in range(300):
    s = get("/api/voice")["accurate"]
    if s["ready"]:
        break
    if s["error"]:
        sys.exit("download error: " + s["error"])
    time.sleep(2)
else:
    sys.exit("model download timed out")
print("model ready", s)

# 2) build a webm/opus clip like the browser's MediaRecorder sends (speech.wav made by Windows TTS)
src = av.open(sys.argv[1])
out_path = "clip.webm"
dst = av.open(out_path, "w", format="webm")
stream = dst.add_stream("libopus", rate=48000)
resampler = av.AudioResampler(format="s16", layout="mono", rate=48000)
for frame in src.decode(audio=0):
    for f in resampler.resample(frame):
        for p in stream.encode(f):
            dst.mux(p)
for p in stream.encode(None):
    dst.mux(p)
dst.close()

# 3) transcribe
with open(out_path, "rb") as f:
    r = post("/api/transcribe", f.read(), "audio/webm")
print("transcribe (first):", r)
if "error" in r:
    sys.exit(1)
with open(out_path, "rb") as f:
    r = post("/api/transcribe", f.read(), "audio/webm")
print("transcribe (warm):", r)
if "error" in r:
    sys.exit(1)
