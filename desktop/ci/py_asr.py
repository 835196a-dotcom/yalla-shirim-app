"""Diagnostics: same Hebrew test audio through (a) ivrit.ai turbo (faster-whisper) and (b) Ozen-v1 with generic generate."""
import sys, time
import numpy as np, soundfile as sf

wavs = sys.argv[1:]

from faster_whisper import WhisperModel
turbo = WhisperModel("ivrit-ai/whisper-large-v3-turbo-ct2", device="cpu", compute_type="int8")
from transformers import AutoModelForSpeechSeq2Seq, AutoTokenizer, AutoFeatureExtractor
from transformers.generation.utils import GenerationMixin
oz = AutoModelForSpeechSeq2Seq.from_pretrained("itayinbar/Ozen-v1")
tok = AutoTokenizer.from_pretrained("itayinbar/Ozen-v1")
fe = AutoFeatureExtractor.from_pretrained("itayinbar/Ozen-v1")
print("ozen generation_config:", oz.generation_config.to_dict())

for w in wavs:
    a, sr = sf.read(w, dtype="float32")
    if a.ndim > 1: a = a.mean(1)
    if sr != 16000:
        a = np.interp(np.linspace(0, len(a), int(len(a) * 16000 / sr), endpoint=False), np.arange(len(a)), a).astype("float32")
    t = time.time(); segs, _ = turbo.transcribe(a, language="he", beam_size=1, without_timestamps=True)
    tt = " ".join(s.text for s in segs); t1 = time.time() - t
    t = time.time(); inp = fe(a, sampling_rate=16000, return_tensors="pt", padding="max_length")
    ids = GenerationMixin.generate(oz, **inp, max_new_tokens=220); ot = tok.decode(ids[0], skip_special_tokens=True); t2 = time.time() - t
    print(f"== {w}\n turbo ({t1:.1f}s): {tt}\n ozen  ({t2:.1f}s): {ot}\n ozen ids head: {ids[0][:6].tolist()}")
