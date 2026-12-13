"""Query language / region detection -> per-engine locale parameters.

Why: forcing en-US on every query made Indonesian questions return English/US junk.
"""
import re
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Optional

_ID_WORDS = {
    "yang", "dan", "di", "ke", "dari", "untuk", "dengan", "pada", "adalah", "ini", "itu", "tidak", "akan", "atau",
    "juga", "saya", "cara", "apa", "bagaimana", "harga", "terbaru", "berita", "resmi", "tentang", "dalam", "oleh",
    "sebagai", "karena", "kapan", "siapa", "dimana", "mengapa", "kenapa", "bisa", "agar", "cari", "inflasi",
    "pemerintah", "provinsi", "kota", "kabupaten", "rupiah", "indonesia", "aceh", "jakarta", "jawa", "sumatera",
    "bali", "kalimantan", "sulawesi", "papua", "banda", "medan", "surabaya", "bandung", "bps", "ojk", "kemenkeu",
    "daerah", "tahun", "bulan", "hari", "tentang", "lowongan", "kerja", "gaji", "pajak", "sekolah", "universitas",
    "jadwal", "hasil", "pertandingan", "resep", "makanan", "wisata", "murah", "terbaik", "gratis", "unduh", "unduhan",
}
_SCRIPTS = [  # (regex, lang)
    (re.compile(r"[\u3040-\u30ff]"), "ja"), (re.compile(r"[\uac00-\ud7af]"), "ko"), (re.compile(r"[\u4e00-\u9fff]"), "zh"),
    (re.compile(r"[\u0600-\u06ff]"), "ar"), (re.compile(r"[\u0400-\u04ff]"), "ru"), (re.compile(r"[\u0e00-\u0e7f]"), "th"),
    (re.compile(r"[\u0900-\u097f]"), "hi"),
]


@dataclass(frozen=True)
class Locale:
    lang: str      # id / en / ...
    country: str   # lower-case country: id / us / gb ...
    hl: str        # Google interface language
    mkt: str       # Bing market
    setlang: str   # Bing UI language
    kl: str        # DuckDuckGo region
    wiki: str      # Wikipedia sub-domain
    accept: str    # Accept-Language header


_L = {
    "id": Locale("id", "id", "id", "id-ID", "id", "id-id", "id", "id-ID,id;q=0.9,en;q=0.6"),
    "en": Locale("en", "us", "en", "en-US", "en", "us-en", "en", "en-US,en;q=0.9"),
    "gb": Locale("en", "gb", "en", "en-GB", "en", "uk-en", "en", "en-GB,en;q=0.9"),
    "au": Locale("en", "au", "en", "en-AU", "en", "au-en", "en", "en-AU,en;q=0.9"),
    "sg": Locale("en", "sg", "en", "en-SG", "en", "sg-en", "en", "en-SG,en;q=0.9"),
    "my": Locale("en", "my", "en", "en-MY", "en", "my-en", "en", "en-MY,en;q=0.9"),
    "in": Locale("en", "in", "en", "en-IN", "en", "in-en", "en", "en-IN,en;q=0.9"),
    "ru": Locale("ru", "ru", "ru", "ru-RU", "ru", "ru-ru", "ru", "ru-RU,ru;q=0.9"),
    "ar": Locale("ar", "sa", "ar", "ar-SA", "ar", "xa-ar", "ar", "ar-SA,ar;q=0.9"),
    "ja": Locale("ja", "jp", "ja", "ja-JP", "ja", "jp-jp", "ja", "ja-JP,ja;q=0.9"),
    "ko": Locale("ko", "kr", "ko", "ko-KR", "ko", "kr-kr", "ko", "ko-KR,ko;q=0.9"),
    "zh": Locale("zh", "cn", "zh-CN", "zh-CN", "zh-hans", "cn-zh", "zh", "zh-CN,zh;q=0.9"),
    "th": Locale("th", "th", "th", "th-TH", "th", "th-th", "th", "th-TH,th;q=0.9"),
    "hi": Locale("hi", "in", "hi", "hi-IN", "hi", "in-hi", "hi", "hi-IN,hi;q=0.9"),
}
_REGION_ALIAS = {"us": "en", "en": "en", "uk": "gb", "gb": "gb", "id": "id", "au": "au", "sg": "sg", "my": "my", "in": "in",
                 "ru": "ru", "sa": "ar", "ar": "ar", "jp": "ja", "ja": "ja", "kr": "ko", "ko": "ko", "cn": "zh", "zh": "zh",
                 "th": "th", "hi": "hi"}


def detect_lang(query: str) -> str:
    for rx, lang in _SCRIPTS:
        if rx.search(query):
            return lang
    words = re.findall(r"[a-zA-Z]+", query.lower())
    if sum(1 for w in words if w in _ID_WORDS) >= 1 and not _looks_english(words):
        return "id"
    return "en"


def _looks_english(words) -> bool:
    en = {"the", "what", "how", "best", "is", "are", "of", "for", "with", "and", "to", "in", "a", "an", "vs", "why", "when"}
    return sum(1 for w in words if w in en) >= 3 and sum(1 for w in words if w in _ID_WORDS) <= 1


def resolve(query: str, region: str = "auto") -> Locale:
    r = (region or "auto").strip().lower()
    if r in _REGION_ALIAS:
        return _L[_REGION_ALIAS[r]]
    return _L[detect_lang(query)]


@dataclass(frozen=True)
class SearchCtx:
    locale: Locale
    time_range: str = "any"  # any / day / week / month / year


_CTX: ContextVar[Optional[SearchCtx]] = ContextVar("osb_search_ctx", default=None)


def set_ctx(query: str, region: str = "auto", time_range: str = "any") -> SearchCtx:
    ctx = SearchCtx(resolve(query, region), time_range if time_range in ("day", "week", "month", "year") else "any")
    _CTX.set(ctx)
    return ctx


def get_ctx(query: str) -> SearchCtx:
    return _CTX.get() or SearchCtx(resolve(query, "auto"))
