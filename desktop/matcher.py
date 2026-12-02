"""Matching a spoken / typed request against the music library.

Works on Hebrew and English names, tolerates speech-recognition mistakes, and
can match a Hebrew request ("בני פרידמן") to an English file name
("Benny Friedman") by comparing consonant skeletons.
"""
import re
import unicodedata

try:
    from rapidfuzz import fuzz as _fuzz

    def _ratio(a, b):
        return _fuzz.ratio(a, b)

    def _partial(a, b):
        return _fuzz.partial_ratio(a, b)

    def _token_set(a, b):
        return _fuzz.token_set_ratio(a, b)
except ImportError:  # slower fallback, same behaviour
    from difflib import SequenceMatcher

    def _ratio(a, b):
        if not a or not b:
            return 0.0
        return 100.0 * SequenceMatcher(None, a, b).ratio()

    def _partial(a, b):
        if not a or not b:
            return 0.0
        short, long_ = (a, b) if len(a) <= len(b) else (b, a)
        n = len(short)
        best = 0.0
        step = max(1, n // 4)
        for i in range(0, max(1, len(long_) - n + 1), step):
            best = max(best, _ratio(short, long_[i:i + n]))
            if best == 100:
                break
        return best

    def _token_set(a, b):
        ta, tb = set(a.split()), set(b.split())
        if not ta or not tb:
            return 0.0
        inter = " ".join(sorted(ta & tb))
        ra = " ".join(sorted(ta - tb))
        rb = " ".join(sorted(tb - ta))
        s1 = (inter + " " + ra).strip()
        s2 = (inter + " " + rb).strip()
        return max(_ratio(s1, s2), _ratio(inter, s1) if inter else 0, _ratio(inter, s2) if inter else 0)


FINALS = str.maketrans("ךםןףץ", "כמנפצ")

# Words people say around the song name that are not part of it
FILLER = {
    "תשמיע", "תשמיעי", "השמע", "תנגן", "תנגני", "נגן", "תפעיל", "תפעילי", "הפעל", "תדליק", "שים", "תשים",
    "לי", "את", "שיר", "השיר", "שירים", "השירים", "של", "בבקשה", "אפשר", "רוצה", "אני", "תן", "בא", "מה",
    "play", "the", "song", "by", "please",
}

NOISE_WORDS = re.compile(r"\b(official|video|audio|lyrics|clip|hd|hq|mp3|kbps|\d{2,3}k)\b", re.I)


def normalize(text):
    """Lower-case, strip niqqud/punctuation, unify final letters."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.translate(FINALS).lower()
    text = NOISE_WORDS.sub(" ", text)
    text = re.sub(r"[_\-–—.,:;!?()\[\]{}\"'״׳`~/\\|+&@#$%^*=<>]", " ", text)
    text = re.sub(r"\b\d{1,3}\b", " ", text)  # track numbers
    return re.sub(r"\s+", " ", text).strip()


def strip_filler(norm_query):
    words = [w for w in norm_query.split() if w not in FILLER]
    return " ".join(words) if words else norm_query


# --- consonant skeletons, to compare Hebrew with Latin spelling ---------------
_HEB = {
    "ב": "B", "ג": "G", "ד": "D", "ה": "", "ו": "", "ז": "S", "ח": "K", "ט": "T", "י": "", "כ": "K",
    "ל": "L", "מ": "M", "נ": "N", "ס": "S", "ע": "", "פ": "B", "צ": "S", "ק": "K", "ר": "R", "ש": "S",
    "ת": "T", "א": "",
}
_LAT_MULTI = [("sch", "S"), ("tch", "S"), ("ch", "K"), ("sh", "S"), ("tz", "S"), ("ts", "S"), ("ph", "B"),
              ("th", "T"), ("ck", "K"), ("kh", "K"), ("zh", "S")]
_LAT = {"b": "B", "v": "B", "f": "B", "p": "B", "w": "B", "g": "G", "j": "G", "d": "D", "t": "T",
        "k": "K", "c": "K", "q": "K", "x": "KS", "l": "L", "m": "M", "n": "N", "r": "R", "s": "S", "z": "S"}


def skeleton(norm_text):
    out = []
    for word in norm_text.split():
        w = word
        for a, b in _LAT_MULTI:
            w = w.replace(a, b)
        sk = []
        for ch in w:
            if ch in _HEB:
                sk.append(_HEB[ch])
            elif ch in _LAT:
                sk.append(_LAT[ch])
            elif ch.isupper():  # already converted from a multi-letter group
                sk.append(ch)
        s = re.sub(r"(.)\1+", r"\1", "".join(sk))
        if s:
            out.append(s)
    return " ".join(out)


def prepare(track):
    """Pre-compute the searchable strings for one track (dict with title/artist/album/path)."""
    title = normalize(track.get("title", ""))
    artist = normalize(track.get("artist", ""))
    album = normalize(track.get("album", ""))
    folders = normalize(track.get("folders", ""))
    full = " ".join(x for x in (title, artist, album, folders) if x)
    return {
        "title": title,
        "artist": artist,
        "full": full,
        "sk_title": skeleton(title),
        "sk_artist": skeleton(artist),
        "sk_full": skeleton(full),
    }


def score(query_norm, query_sk, p):
    """0..100: how well a query matches a prepared track."""
    if not query_norm:
        return 0.0
    s_text = max(
        _token_set(query_norm, p["full"]),
        _partial(query_norm, p["title"]) if len(query_norm) >= 4 else 0,
        _ratio(query_norm, p["title"]),
    )
    s_sk = 0.0
    if query_sk and len(query_sk.replace(" ", "")) >= 3:
        s_sk = 0.92 * max(_token_set(query_sk, p["sk_full"]), _ratio(query_sk, p["sk_title"]))
    return max(s_text, s_sk)


def artist_score(query_norm, query_sk, p):
    if not p["artist"]:
        return 0.0
    s = _ratio(query_norm, p["artist"])
    if query_sk and p["sk_artist"]:
        s = max(s, 0.95 * _ratio(query_sk, p["sk_artist"]))
    return s


def search(queries, library, limit=25):
    """queries: list of alternatives from speech recognition (best first).

    Returns (mode, results) where mode is "artist" (play everything by that
    artist) or "songs" (best matches first). Each result is (score, track).
    """
    best_mode, best_results, best_top = "songs", [], -1.0
    variants = []
    for qi, raw in enumerate(queries[:5]):
        full = normalize(raw)
        short = strip_filler(full)
        # with and without words like "תשמיע לי", which can also be part of a title ("יש לי כוח")
        for v, extra in ((short, 0), (full, 1)):
            if v and v not in [x[0] for x in variants]:
                variants.append((v, qi * 2 + extra))  # prefer the recogniser's first guess
    for qn, penalty in variants:
        qs = skeleton(qn)

        # 1) Is the whole request an artist name?
        by_artist = {}
        for t in library:
            a = artist_score(qn, qs, t["_p"])
            if a >= 86:
                by_artist.setdefault(t["_p"]["artist"], []).append((a, t))
        if by_artist:
            artist_key, hits = max(by_artist.items(), key=lambda kv: (max(h[0] for h in kv[1]), len(kv[1])))
            top = max(h[0] for h in hits) - penalty
            # only when the request does not also name a specific song
            song_hits = sorted(((score(qn, qs, t["_p"]), t) for t in library), key=lambda x: -x[0])
            title_strong = song_hits and _ratio(qn, song_hits[0][1]["_p"]["title"]) >= 80
            if len(hits) >= 2 and not title_strong and top > best_top:
                best_mode, best_results, best_top = "artist", sorted(hits, key=lambda h: h[1].get("title", "")), top
                continue
        else:
            song_hits = sorted(((score(qn, qs, t["_p"]), t) for t in library), key=lambda x: -x[0])

        if song_hits:
            top = song_hits[0][0] - penalty
            if top > best_top:
                best_mode, best_results, best_top = "songs", song_hits[:limit], top
    return best_mode, best_results
