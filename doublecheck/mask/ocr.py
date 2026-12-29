from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path
from typing import Final, Protocol

from doublecheck.mask.ocr_text import (
    Lines, _digit, _glued_runs, _ndigits, _number_word, fold, split_number, text_of, unglue,
)

DET_FILE: Final = "rep_fast_base-1b89ebf9.onnx"
DET_SHA256: Final = "1b89ebf9b6a5e01eb21b1775efc54aab6dbf8c726dcce938e40ddcb91404b43a"
RECO_FILE: Final = "crnn_vgg16_bn-743599aa.onnx"
RECO_SHA256: Final = "743599aa33cb4d254e14f3fe013f1c2a49eaff1329a7ec451844a0caa4f84bc5"
SECOND_FILE: Final = "parseq-00b40714.onnx"
SECOND_SHA256: Final = "00b40714e00039c8c04891e5fd98ad5cb46c34fa7133ba09e2a55d4b28d42a68"
SECOND_READ_MIN: Final = 0.95
MIN_DPI: Final = 300
MIN_DIGIT_CONFIDENCE: Final = 0.5
MIN_IMAGE_PX: Final = 32
MAX_IMAGE_PIXELS: Final = 40_000_000
MAX_PAGE_PIXELS: Final = 80_000_000
THREADS: Final = 4
PAGE_WIDTH: Final = 1275
TILE: Final = 1024
OVERLAP: Final = 128


class OcrError(Exception):
    ...


class OcrRefusal(Exception):

    def __init__(self, code: str, why: str) -> None:
        super().__init__(code)
        self.code, self.why = code, why


class Reader(Protocol):
    def read(self, image: object) -> Lines: ...


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def verify(models: Path) -> tuple[Path, Path, Path]:
    if "http" in str(models).lower():
        raise OcrError("the OCR model path must be a local folder")
    models = Path(models)
    files = ((models / DET_FILE, DET_SHA256), (models / RECO_FILE, RECO_SHA256), (models / SECOND_FILE, SECOND_SHA256))
    if not all(path.is_file() for path, _ in files):
        raise OcrError("the OCR model files are missing")
    if any(_sha256(path) != pin for path, pin in files):
        raise OcrError("an OCR model file is not the pinned file")
    return files[0][0], files[1][0], files[2][0]


def second_read(first: str, first_confidence: float, second: str, second_confidence: float) -> tuple[str, float]:
    if (
        first_confidence < MIN_DIGIT_CONFIDENCE
        and second_confidence >= SECOND_READ_MIN
        and _ndigits(fold(second)) == _ndigits(fold(first))
    ):
        return second, second_confidence
    return first, first_confidence


class OnnxReader:

    def __init__(self, models: Path) -> None:
        det, reco, second = verify(models)
        import onnxruntime as ort

        ort.disable_telemetry_events()
        from onnxtr.models import crnn_vgg16_bn, fast_base, ocr_predictor, parseq, recognition_predictor
        from onnxtr.models.engine import EngineConfig

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = THREADS
        opts.inter_op_num_threads = 1
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        cfg = EngineConfig(providers=["CPUExecutionProvider"], session_options=opts)
        self._predict = ocr_predictor(
            det_arch=fast_base(str(det), engine_cfg=cfg),
            reco_arch=crnn_vgg16_bn(str(reco), engine_cfg=cfg),
            assume_straight_pages=True, straighten_pages=False, detect_orientation=False, detect_language=False,
        )
        self._second = recognition_predictor(parseq(str(second), engine_cfg=cfg))
        self._first = recognition_predictor(crnn_vgg16_bn(str(reco), engine_cfg=cfg))

    def _trim_reads(self, tile: object, got: list[list[object]], boxes: list[tuple[float, ...]]) -> None:
        h, w = tile.shape[:2]
        others = [(x0 * w, y0 * h, x1 * w, y1 * h) for x0, y0, x1, y1 in boxes]
        cut = []
        for g in got:
            if not _digit(str(g[3])):
                continue
            ax, ay, bx, by = g[5]
            side = overlap((ax * w, ay * h, bx * w, by * h), others)
            if side is not None:
                if side[0] == "right":
                    bx = max(ax + 1 / w, side[1] / w - 1 / w)
                else:
                    ax = min(bx - 1 / w, side[1] / w + 1 / w)
                g[5] = (ax, ay, bx, by)
                cut.append(g)
        if not cut:
            return
        import numpy as np
        from onnxtr.utils.geometry import extract_crops

        trimmed = np.array([g[5] for g in cut], dtype=np.float32)
        crops = extract_crops(tile, trimmed, channels_last=True)
        for g, (value, confidence) in zip(cut, self._first(crops)):
            g[3], g[4] = value, float(confidence)

    def _second_reads(self, tile: object, got: list[list[object]]) -> None:
        unsure = [g for g in got if _digit(str(g[3])) and float(g[4]) < MIN_DIGIT_CONFIDENCE]
        if not unsure:
            return
        import numpy as np
        from onnxtr.utils.geometry import extract_crops

        boxes = np.array([g[5] for g in unsure], dtype=np.float32)
        crops = extract_crops(tile, boxes, channels_last=True)
        for g, (value, confidence) in zip(unsure, self._second(crops)):
            g[3], g[4] = second_read(str(g[3]), float(g[4]), value, float(confidence))

    def read(self, image: object) -> Lines:
        import numpy as np

        img = image
        if img.mode in ("1", "P"):
            img = img.convert("L")
        if img.width > PAGE_WIDTH:
            img = img.resize((PAGE_WIDTH, round(img.height * PAGE_WIDTH / img.width)))
        page = np.asarray(img.convert("RGB"))
        height, width = page.shape[:2]
        words: list[tuple[float, float, float, str, float]] = []
        for y0, (top, bottom) in _cores(height):
            for x0, (left, right) in _cores(width):
                tile = page[y0 : y0 + TILE, x0 : x0 + TILE]
                h, w = tile.shape[:2]
                doc = self._predict([tile])
                got: list[list[object]] = []
                boxes: list[tuple[float, float, float, float]] = []
                for block in doc.pages[0].blocks:
                    for line in block.lines:
                        for word in line.words:
                            (ax, ay), (bx, by) = word.geometry
                            box = (ax, ay, bx, by)
                            boxes.append(box)
                            cx, cy = x0 + (ax + bx) / 2 * w, y0 + (ay + by) / 2 * h
                            if left <= cx < right and top <= cy < bottom:
                                got.append([cy, cx, (by - ay) * h, word.value, float(word.confidence), box])
                self._trim_reads(tile, got, boxes)
                self._second_reads(tile, got)
                words += [(g[0], g[1], g[2], g[3], g[4]) for g in got]
        return _lines(words)


def _same_line(a: tuple[float, ...], b: tuple[float, ...]) -> bool:
    return min(a[3], b[3]) - max(a[1], b[1]) >= 0.5 * min(a[3] - a[1], b[3] - b[1])


def overlap(box: tuple[float, ...], others: list[tuple[float, ...]]) -> tuple[str, float] | None:
    side: tuple[str, float] | None = None
    for nb in others:
        if nb == box or not _same_line(box, nb):
            continue
        if box[0] < nb[0] < box[2]:
            side = ("right", nb[0])
        elif box[0] < nb[2] < box[2]:
            side = side or ("left", nb[2])
    return side


def _starts(size: int) -> list[int]:
    if size <= TILE:
        return [0]
    starts = list(range(0, size - TILE, TILE - OVERLAP))
    return [*starts, size - TILE]


def _cores(size: int) -> list[tuple[int, tuple[float, float]]]:
    starts = _starts(size)
    cuts = [(b + a + TILE) / 2 for a, b in zip(starts, starts[1:])]
    return [(s, (lo, hi)) for s, lo, hi in zip(starts, [0.0, *cuts], [*cuts, float(size)])]


def _lines(words: list[tuple[float, float, float, str, float]]) -> Lines:
    lines: list[list[tuple[float, float, float, str, float]]] = []
    for word in sorted(words):
        if lines and abs(word[0] - lines[-1][0][0]) <= word[2] / 2:
            lines[-1].append(word)
        else:
            lines.append([word])
    return [[(t, c) for _, _, _, t, c in sorted(line, key=lambda w: w[1])] for line in lines]


@lru_cache(maxsize=2)
def load(models: str) -> Reader:
    return OnnxReader(Path(models))


def dpi(image_px: tuple[int, int], page_pt: tuple[float, float]) -> float:
    return min(image_px[0] * 72 / page_pt[0], image_px[1] * 72 / page_pt[1])


def low_confidence(lines: Lines) -> bool:
    return any(_number_word(w) and c < MIN_DIGIT_CONFIDENCE for line in lines for w, c in line)


def has_digit_word(lines: Lines) -> bool:
    return any(_number_word(w) for line in lines for w, _ in line)


def _pixels(width: object, height: object) -> int:
    try:
        w, h = float(width), float(height)
    except (TypeError, ValueError, OverflowError):
        return MAX_IMAGE_PIXELS + 1
    if not (w.is_integer() and h.is_integer() and w > 0 and h > 0):
        return MAX_IMAGE_PIXELS + 1
    return int(w) * int(h)


def _inline(page: object) -> list[int]:
    from pypdf.generic import ContentStream

    contents = page.get_contents()
    if contents is None:
        return []
    if not isinstance(contents, ContentStream):
        contents = ContentStream(contents, page.pdf)
    sizes = []
    for operands, operator in contents.operations:
        if operator == b"INLINE IMAGE":
            got = operands["settings"]
            sizes.append(_pixels(got.get("/W", got.get("/Width")), got.get("/H", got.get("/Height"))))
    return sizes


def _declared(page: object) -> list[int]:
    from pypdf.generic import DictionaryObject

    sizes: list[int] = []
    seen: set[int] = set()
    stack = [page.get("/Resources")]
    while stack:
        res = stack.pop()
        res = res.get_object() if res is not None else None
        if not isinstance(res, DictionaryObject) or id(res) in seen:
            continue
        seen.add(id(res))
        xobjects = res.get("/XObject")
        xobjects = xobjects.get_object() if xobjects is not None else None
        if not isinstance(xobjects, DictionaryObject):
            continue
        for ref in xobjects.values():
            x = ref.get_object()
            if not isinstance(x, DictionaryObject):
                continue
            if x.get("/Subtype") == "/Image":
                sizes.append(_pixels(x.get("/Width"), x.get("/Height")))
                for mask in (x.get("/SMask"), x.get("/Mask")):
                    mask = mask.get_object() if mask is not None else None
                    if isinstance(mask, DictionaryObject):
                        sizes.append(_pixels(mask.get("/Width"), mask.get("/Height")))
            elif x.get("/Subtype") == "/Form":
                stack.append(x.get("/Resources"))
    return sizes + _inline(page)


def _all_images(page: object) -> list[object]:
    import pypdf
    from PIL import Image

    sizes = _declared(page)
    if any(n > MAX_IMAGE_PIXELS for n in sizes) or sum(sizes) > MAX_PAGE_PIXELS:
        raise OcrRefusal("R8", "too_large")
    cap = 4 * max(sizes, default=0) + 1_000_000
    saved, pillow_cap = pypdf.overwrite_configuration(), Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS // 2
    try:
        pypdf.overwrite_configuration(
            zlib_maximum_output_length=cap, lzw_maximum_output_length=cap, run_length_maximum_output_length=cap,
            brotli_maximum_output_length=cap, image_maximum_buffer_size=cap,
        )
        images = [f.image for f in page.images]
        if any(img.width * img.height not in sizes for img in images):
            raise OcrRefusal("R8", "too_large")
        return images
    finally:
        pypdf.overwrite_configuration(saved)
        Image.MAX_IMAGE_PIXELS = pillow_cap


def scan_page(page: object, reader: Reader, min_chars: int) -> str:
    every = _all_images(page)
    images = [img for img in every if min(img.size) >= MIN_IMAGE_PX]
    if not images:
        raise OcrRefusal("R1", "no_text")
    for img in every:
        if min(img.size) < MIN_IMAGE_PX and has_digit_word(reader.read(img)):
            raise OcrRefusal("R3", "image_text")
    box = page.mediabox
    size = (float(box.width), float(box.height))
    texts: list[str] = []
    read: list[str] = []
    for img in images:
        if dpi(img.size, size) < MIN_DPI:
            raise OcrRefusal("R2", "low_dpi")
        lines = reader.read(img)
        if low_confidence(lines):
            raise OcrRefusal("R2", "low_confidence")
        texts.append(text_of(lines))
        read += [w for line in lines for w, _ in line]
    text = "\n".join(texts)
    if split_number(text) or any(_glued_runs(w) for w in read):
        raise OcrRefusal("R2", "split")
    if len("".join(text.split())) < min_chars:
        raise OcrRefusal("R1", "no_text")
    return text


def image_text(page: object, reader: Reader, min_chars: int) -> None:
    for img in _all_images(page):
        if has_digit_word(reader.read(img)):
            raise OcrRefusal("R3", "image_text")


__all__ = [
    "MIN_DIGIT_CONFIDENCE", "MIN_DPI", "MIN_IMAGE_PX", "OcrError", "OcrRefusal", "OnnxReader", "Reader",
    "SECOND_READ_MIN", "second_read",
    "image_text", "scan_page",
    "dpi", "fold", "has_digit_word", "load", "low_confidence", "split_number", "text_of", "unglue", "verify",
]
