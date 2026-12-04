"""Read text from pictures inside PDFs (scanned pages, slides saved as images).

OCR is optional. Install it with:  pip install "study-kit[ocr]"
Everything runs on this computer. The first use of a language downloads its small model
(about 8 to 30 MB) into the .studykit/models folder; after that it works offline.
"""

import importlib.util
import os
import sys
from pathlib import Path

from studykit import pdf_tools, storage

# What the user can download. The models are per script, not per language: one model reads
# every language written in that script.
LANGUAGES = {
    "en": "English",
    "ko": "Korean",
    "ru": "Russian, Ukrainian, Belarusian",
    "cyrillic": "Other Cyrillic (Kazakh, Bulgarian, Serbian...)",
    "latin": "Latin script (Spanish, French, German, Turkish...)",
    "zh": "Chinese and Japanese",
    "ar": "Arabic",
    "hi": "Hindi (Devanagari)",
    "th": "Thai",
    "el": "Greek",
    "ta": "Tamil",
    "te": "Telugu",
}
# language -> name of the model in RapidOCR's LangRec (English uses the model it ships with)
_MODEL_NAMES = {
    "ko": "KOREAN",
    "ru": "ESLAV",
    "cyrillic": "CYRILLIC",
    "latin": "LATIN",
    "zh": "CH",
    "ar": "ARABIC",
    "hi": "DEVANAGARI",
    "th": "TH",
    "el": "EL",
    "ta": "TA",
    "te": "TE",
}
DEFAULT_LANGUAGE = "ko"
MIN_TEXT_CHARS = 20  # a page with fewer typed characters than this is treated as a picture
RENDER_SCALE = 2.5  # 72 dpi x 2.5 = 180 dpi: sharp enough to read, fast enough to wait for

_engines: dict = {}


class OcrError(pdf_tools.PdfToolError):
    """A problem the user can understand (a PdfToolError, so existing handlers catch it)."""


class OcrNotInstalled(OcrError):
    """The optional OCR packages are missing."""


class OcrCancelled(Exception):
    """The user pressed Cancel."""


def is_available() -> bool:
    """True if all OCR packages are installed."""
    return all(importlib.util.find_spec(name) for name in ("rapidocr", "onnxruntime", "pypdfium2"))


def models_dir() -> Path:
    """Where the language models are kept (next to the data file)."""
    return storage.data_path().parent / "models"


def _not_installed() -> OcrNotInstalled:
    return OcrNotInstalled('OCR is not installed. Run:  pip install "study-kit[ocr]"')


def _engine(lang: str):
    """Create (once per language) the OCR engine."""
    if lang not in LANGUAGES:
        raise OcrError(f"Unknown language '{lang}'. Choose from: {', '.join(LANGUAGES)}")
    if lang in _engines:
        return _engines[lang]
    try:
        from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR
    except ImportError:
        raise _not_installed() from None

    # A windowed .exe has no console; make sure libraries that print progress don't crash.
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w"))  # noqa: SIM115

    params = {"Global.model_root_dir": str(models_dir()), "Global.log_level": "warning"}
    if lang != "en":  # English uses the default models that RapidOCR ships with
        params.update(
            {
                "Rec.lang_type": getattr(LangRec, _MODEL_NAMES[lang]),
                "Rec.ocr_version": OCRVersion.PPOCRV5,
                "Rec.model_type": ModelType.MOBILE,
            }
        )
    try:
        models_dir().mkdir(parents=True, exist_ok=True)
        engine = RapidOCR(params=params)
    except Exception as error:
        raise OcrError(
            f"Could not load the {LANGUAGES[lang]} OCR model. The first use needs an internet "
            f"connection to download it. ({type(error).__name__})"
        ) from None
    _engines[lang] = engine
    return engine


# ---------- Which languages are downloaded, and which one lectures use ----------


def _ready_languages() -> list:
    return list(storage.load()["settings"].get("ocr_ready") or [])


def _mark_ready(lang: str) -> None:
    ready = _ready_languages()
    if lang not in ready:
        data = storage.load()
        data["settings"]["ocr_ready"] = ready + [lang]
        storage.save(data)


def is_ready(lang: str) -> bool:
    """Has this language been downloaded and loaded successfully on this computer?"""
    return lang == "en" or lang in _ready_languages()


def get_language() -> str:
    """The language lectures are read in when AI Study has to use OCR."""
    value = storage.load()["settings"].get("ocr_language", DEFAULT_LANGUAGE)
    return value if value in LANGUAGES else DEFAULT_LANGUAGE


def set_language(lang: str) -> None:
    set_languages([lang])


MAX_LANGUAGES = 2  # lectures in two languages at once (for example English and Korean)


def get_languages() -> list[str]:
    """The languages lectures are read in (one or two); the first is the main one."""
    settings = storage.load()["settings"]
    chosen = [c for c in settings.get("ocr_languages") or [] if c in LANGUAGES]
    if not chosen:
        chosen = [get_language()]
    return chosen[:MAX_LANGUAGES]


def set_languages(langs: list[str]) -> None:
    langs = [c for i, c in enumerate(langs) if c not in langs[:i]]
    unknown = [c for c in langs if c not in LANGUAGES]
    if unknown or not langs:
        raise OcrError(f"Unknown language '{unknown[0] if unknown else ''}'.")
    data = storage.load()
    data["settings"]["ocr_languages"] = langs[:MAX_LANGUAGES]
    data["settings"]["ocr_language"] = langs[0]
    storage.save(data)


def download(lang: str) -> None:
    """Fetch the model of one language (needs the internet the first time).

    RapidOCR only downloads a model when it first reads a picture, so a small blank picture is
    read here to make it happen. The language is marked as ready only if that worked.
    """
    import numpy

    _read(_engine(lang), numpy.full((64, 256, 3), 255, dtype=numpy.uint8), lang)
    _mark_ready(lang)


def _open_document(path):
    """Open the PDF with the page renderer."""
    try:
        import pypdfium2
    except ImportError:
        raise _not_installed() from None
    try:
        return pypdfium2.PdfDocument(str(path))
    except Exception:
        raise OcrError(f"Could not draw the pages of {Path(path).name}") from None


def render_page(document, index: int):
    """Draw one page as a picture."""
    return document[index].render(scale=RENDER_SCALE).to_pil()


def recognize(image, lang: str) -> str:
    """Read the text in one picture. Lines come back top to bottom."""
    import numpy

    result = _read(_engine(lang), numpy.array(image.convert("RGB")), lang)
    lines = result.txts or ()
    return "\n".join(line.strip() for line in lines if line and line.strip())


def _box(points):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _overlap(a, b) -> bool:
    """Do two text boxes cover mostly the same place?"""
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    if width <= 0 or height <= 0:
        return False
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])) or 1
    return width * height / smaller > 0.5


def _lines(image, lang: str) -> list[tuple]:
    """(box, text, score) of every line one language's model reads in the picture."""
    import numpy

    result = _read(_engine(lang), numpy.array(image.convert("RGB")), lang)
    texts = list(result.txts or ())
    boxes = result.boxes if result.boxes is not None else []
    scores = result.scores if result.scores is not None else []
    found = []
    for number, text in enumerate(texts):
        if not text or not text.strip():
            continue
        box = _box(boxes[number]) if number < len(boxes) else (0, number * 10, 1, number * 10 + 9)
        found.append((box, text.strip(), float(scores[number]) if number < len(scores) else 0.0))
    return found


def merge_lines(per_language: list[list[tuple]]) -> str:
    """Combine what several language models read: where two read the same place, the more
    confident reading wins, so a bilingual slide keeps both its English and its Korean lines."""
    merged: list[tuple] = []
    for lines in per_language:
        for box, text, score in lines:
            same = next((i for i, m in enumerate(merged) if _overlap(box, m[0])), None)
            if same is None:
                merged.append((box, text, score))
            elif score > merged[same][2]:
                merged[same] = (box, text, score)
    merged.sort(key=lambda m: ((m[0][1] + m[0][3]) // 20, m[0][0]))  # rows top to bottom, then left to right
    return "\n".join(text for _, text, _ in merged)


def recognize_many(image, langs: list[str]) -> str:
    """Read one picture in one or two languages."""
    if len(langs) == 1:
        return recognize(image, langs[0])
    return merge_lines([_lines(image, lang) for lang in langs])


# ---------- Automatic choice of language ----------

GOOD_SCORE = 0.8  # below this average confidence the page may be in another language


def is_auto() -> bool:
    return bool(storage.load()["settings"].get("ocr_auto", True))


def set_auto(value: bool) -> None:
    data = storage.load()
    data["settings"]["ocr_auto"] = bool(value)
    storage.save(data)


def _average(lines: list[tuple]) -> float:
    return sum(score for _, _, score in lines) / len(lines) if lines else 0.0


def recognize_adaptive(image, langs: list[str]) -> str:
    """Read a picture in the chosen languages; if the reading looks unsure, also try the
    other languages that are already downloaded and keep the lines each reads best."""
    others = [c for c in LANGUAGES if c not in langs and is_ready(c) and c != "en"]
    if not is_auto() or not others:
        return recognize_many(image, langs)
    readings = [_lines(image, lang) for lang in langs]
    if _average([line for lines in readings for line in lines]) < GOOD_SCORE:
        for lang in others[:2]:
            try:
                readings.append(_lines(image, lang))
            except OcrError:
                continue
    return merge_lines(readings)


def _read(engine, array, lang: str):
    """Run the engine; a failed model download becomes a readable error."""
    try:
        return engine(array)
    except Exception as error:
        raise OcrError(
            f"Could not load the {LANGUAGES[lang]} OCR model. The first use needs an internet "
            f"connection to download it. ({type(error).__name__})"
        ) from None


def extract_text_ocr(
    source, output, lang: str = "en", force: bool = False, progress=None, cancel=None
) -> dict:
    """Write the text of every page into a .txt file, reading pictures with OCR.

    Pages that already contain typed text are copied as they are, unless `force` is True
    (then every page is read as a picture, which also finds text inside images next to
    typed text). `progress(done, total)` is called after each page. `cancel` is an object
    with `is_set()`; when it becomes true, OcrCancelled is raised and no file is written.
    Returns {'characters': ..., 'pages': ..., 'ocr_pages': ...}.
    """
    reader = pdf_tools.open_pdf(source)
    total = len(reader.pages)
    document = None
    chunks = []
    characters = ocr_pages = 0
    for index, page in enumerate(reader.pages):
        if cancel is not None and cancel.is_set():
            raise OcrCancelled()
        text = (page.extract_text() or "").strip()
        if force or len(text) < MIN_TEXT_CHARS:
            if document is None:
                document = _open_document(source)
            text = recognize(render_page(document, index), lang).strip()
            ocr_pages += 1
        characters += len(text)
        chunks.append(f"--- Page {index + 1} ---\n{text}")
        if progress is not None:
            progress(index + 1, total)

    output = Path(output)
    try:
        output.write_text("\n\n".join(chunks), encoding="utf-8")
    except OSError as error:
        raise OcrError(f"Could not save {output.name}: {error.strerror}") from None
    return {"characters": characters, "pages": total, "ocr_pages": ocr_pages}
