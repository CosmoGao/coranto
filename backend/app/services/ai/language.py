import re
from functools import lru_cache
from threading import Lock

from langdetect.detector_factory import PROFILES_DIRECTORY, DetectorFactory
from langdetect.lang_detect_exception import LangDetectException

DEFAULT_LANG = "zh-CN"
LANGUAGE_CODE = re.compile(r"^[a-z]{2,3}(?:-[a-z0-9]{2,8})*$", re.I | re.ASCII)
_detector_lock = Lock()
_ALIASES = {"eng": "en", "zho": "zh", "chi": "zh", "cmn": "zh", "jpn": "ja"}


def locale_key(language: str) -> str:
    parts = language.strip().replace("_", "-").lower().split("-")
    return "-".join(
        [_ALIASES.get(parts[0], parts[0])]
        + [p.upper() if len(p) == 2 else p.title() if len(p) == 4 else p for p in parts[1:]]
    )


def same_language(detected: str | None, target: str) -> bool:
    if not detected:
        return False
    detected_base, _, detected_region = locale_key(detected).partition("-")
    target_base, _, target_region = locale_key(target).partition("-")
    if detected_base != target_base:
        return False
    if target_base == "zh":
        traditional = {"Hant", "TW", "HK", "MO"}
        return (detected_region.split("-")[0] in traditional) == (
            target_region.split("-")[0] in traditional
        )
    return True


@lru_cache(maxsize=1)
def _factory() -> DetectorFactory:
    factory = DetectorFactory()
    factory.load_profile(PROFILES_DIRECTORY)
    factory.set_seed(0)
    return factory


def detect_language(title: str, content: str) -> str | None:
    with _detector_lock:
        factory = _factory()
    try:
        detector = factory.create()
        detector.append(f"{title}\n{content[:4500]}")
        languages = detector.get_probabilities()
        if languages and languages[0].prob >= 0.9:
            return locale_key(languages[0].lang)
    except LangDetectException:
        # 空文或纯数字可由结构化加工识别，阅读器仍可打开原文。
        pass
    return None
