from __future__ import annotations

import hashlib
import os
import socket
from pathlib import Path
from typing import Final

from doublecheck.reader.scan import home as scan_home

DOCTR_DIR: Final = scan_home.doctr_dir()
DOCTR_FILES: Final = {
    "det": "rep_fast_base-1b89ebf9.onnx",
    "reco": "crnn_vgg16_bn-743599aa.onnx",
}
RAPID_SHA: Final = {
    "PP-OCRv6_det_small.onnx": "090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f",
    "PP-OCRv6_rec_small.onnx": "6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884",
    "ch_ppocr_mobile_v2.0_cls_mobile.onnx": "e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c",
}
THREADS: Final = 4
OCRIA_SHA: Final = {
    "LICENSE": "f1cee1fc810a9ba0553df347ca1238eb43efb4c9c87f590a8b17a06af6dcfd46",
    "det.meta.json": "ada6b3c5de0800eb43fa81dbec714d47cd2a712a22952ef23cf38c805b27350e",
    "det.onnx": "1b02389ed66947eedf208dbf8547491d8c03a929b4e17b9529a9b601a21f7f83",
    "manifest.json": "141e74c4b8bf7f793d83e80cb4a6904297ceceec269e4f1928147fd14de937eb",
    "rec_cjk.charset.json": "0e48eca81c1c0afa5a3e081fdf5fcbdc669e746e7e0a7f264e85ac76c496035b",
    "rec_cjk.meta.json": "955ab1af09fed77c7da9449693e4a1aab79ca50c9fb258a4c431e9acec0e21dd",
    "rec_cjk.onnx": "369272ef08815c473f99c54f7835ccb9efe3c30f44ae0ee140cd30cf04bfd266",
    "rec_latin.charset.json": "28750343723775058ac5f5455bca5d23bd31a9f93d887ae70260e3ac029988d0",
    "rec_latin.meta.json": "955ab1af09fed77c7da9449693e4a1aab79ca50c9fb258a4c431e9acec0e21dd",
    "rec_latin.onnx": "5e97fcd6a2ce80dc0dbf7f5765d1536344dd6f89bb83444861b6d9432940db10",
    "rec_latin.u8.onnx": "30cae919d054ab25a4cd161d268b3c8b54001d5a360fccb5a7c7385be3874508",
    "rec_rtl.charset.json": "8ad9b8f6c1bdc17b42a2351948e84a73c487f5bed7f783bc5e8474efad126a80",
    "rec_rtl.meta.json": "1094046ecf470064c93cf757f569691e81f664fb62fbd1cbca0cc8421dd8c488",
    "rec_rtl.onnx": "672586fdadcd5666887eafa9b58809644ec2e6d966884b3fcb16f2dfe6ed1637",
    "rec_world.charset.json": "ebfd39142cec3f267eda2b81b42966ac9b0f73841a52285770f4db40a016d689",
    "rec_world.meta.json": "955ab1af09fed77c7da9449693e4a1aab79ca50c9fb258a4c431e9acec0e21dd",
    "rec_world.onnx": "48ecf28f1643f8a606e9fb15a523ef5480bc69d552a6fff70062262286ad588a",
    "router.onnx": "daccb2e3ce3891b7cb95037ada3861e05fd288d7678d2a1e662d9483e04dd361",
    "runtime/onnxruntime.dll": "cb2fa518b18356617f6f9f460c012501da2819ec7e5c1d80bd8f5de20492db0c",
    "tablenet.onnx": "29835cbe0fb30eef1594b255fa474d2bffc261c01439dd6a6c4b8bb38aedfeba",
    "tablenet_axial.bin": "de72d28d308d8fac68c7d7277312abab36ba35a2c53fd71c79bdf6f149727921",
}
LITEPARSE_VERSION: Final = "2.23.3"


class NetworkRefused(OSError):
    ...


def _refuse(*_a: object, **_k: object) -> None:
    raise NetworkRefused("a page reader opens no network connection")


_REAL_SOCKET: Final = socket.socket
_REAL_CONNECT: Final = socket.create_connection
_REAL_GAI: Final = socket.getaddrinfo
LOOPBACK: Final = ("127.0.0.1", "::1", "localhost")


class _LoopSocket(_REAL_SOCKET):
    def connect(self, address):
        host = address[0] if isinstance(address, tuple) else address
        if host not in LOOPBACK:
            raise NetworkRefused(f"a page reader talks to 127.0.0.1 only, not {host}")
        return super().connect(address)


def _loop_connect(address, *a, **k):
    if address[0] not in LOOPBACK:
        raise NetworkRefused(f"a page reader talks to 127.0.0.1 only, not {address[0]}")
    return _REAL_CONNECT(address, *a, **k)


def _loop_gai(host, *a, **k):
    if host not in LOOPBACK:
        raise NetworkRefused(f"a page reader talks to 127.0.0.1 only, not {host}")
    return _REAL_GAI(host, *a, **k)


def loopback_only() -> None:
    socket.socket = _LoopSocket
    socket.create_connection = _loop_connect
    socket.getaddrinfo = _loop_gai


class _NoSocket(_REAL_SOCKET):
    def __init__(self, *_a: object, **_k: object) -> None:
        raise NetworkRefused("a page reader opens no network connection")


def no_network() -> None:
    socket.socket = _NoSocket
    socket.create_connection = _refuse
    socket.getaddrinfo = _refuse
    os.environ["HF_HUB_OFFLINE"] = "1"


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with Path(p).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def split_line(text: str, box: list[float], conf: float | None) -> list[dict[str, object]]:
    words = text.split()
    if not words:
        return []
    x0, y0, x1, y1 = box
    n = max(len(text), 1)
    out, pos = [], 0
    for w in words:
        start = text.index(w, pos)
        end = start + len(w)
        pos = end
        out.append({"text": w, "box": [round(x0 + (x1 - x0) * start / n, 1), round(y0, 1),
                                        round(x0 + (x1 - x0) * end / n, 1), round(y1, 1)], "conf": conf})
    return out


class DocTR:
    name: Final = "doctr"

    def __init__(self, models: Path = DOCTR_DIR) -> None:
        files = {k: Path(models) / v for k, v in DOCTR_FILES.items()}
        missing = [str(p) for p in files.values() if not p.is_file()]
        if missing:
            raise FileNotFoundError("docTR cannot start: " + scan_home.MISSING + "; missing: " + ", ".join(missing))
        import onnxruntime as ort

        ort.disable_telemetry_events()
        from onnxtr.models import crnn_vgg16_bn, fast_base, ocr_predictor
        from onnxtr.models.engine import EngineConfig

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = THREADS
        opts.inter_op_num_threads = 1
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        opts.enable_cpu_mem_arena = False
        cfg = EngineConfig(providers=["CPUExecutionProvider"], session_options=opts)
        self._predict = ocr_predictor(det_arch=fast_base(str(files["det"]), engine_cfg=cfg),
                                      reco_arch=crnn_vgg16_bn(str(files["reco"]), engine_cfg=cfg),
                                      assume_straight_pages=True, straighten_pages=False, detect_orientation=False,
                                      detect_language=False)
        from importlib.metadata import version

        self.version = f"onnxtr {version('onnxtr')} fast_base+crnn_vgg16_bn"
        self.settings = {"threads": THREADS, "cpu_mem_arena": False, "det": DOCTR_FILES["det"], "reco": DOCTR_FILES["reco"],
                         "tiling": "none (whole picture)", "assume_straight_pages": True}

    def read(self, arr) -> tuple[list[dict[str, object]], object]:
        export = self._predict([arr]).export()
        items: list[dict[str, object]] = []
        for pg in export.get("pages", []):
            h, w = pg["dimensions"]
            for block in pg.get("blocks", []):
                for line in block.get("lines", []):
                    for word in line.get("words", []):
                        (x0, y0), (x1, y1) = word["geometry"][0], word["geometry"][-1]
                        items.append({"text": str(word["value"]),
                                      "box": [round(x0 * w, 1), round(y0 * h, 1), round(x1 * w, 1), round(y1 * h, 1)],
                                      "conf": round(float(word.get("confidence", 0.0)), 4)})
        return items, export


class DocTRTiled:

    name: Final = "doctr-tiled"

    def __init__(self, models: Path = DOCTR_DIR) -> None:
        from doublecheck.mask import ocr

        self._ocr = ocr
        det, reco, second = ocr.verify(Path(models))
        import onnxruntime as ort

        ort.disable_telemetry_events()
        from onnxtr.models import crnn_vgg16_bn, fast_base, ocr_predictor, parseq, recognition_predictor
        from onnxtr.models.engine import EngineConfig

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = ocr.THREADS
        opts.inter_op_num_threads = 1
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        opts.enable_cpu_mem_arena = False
        cfg = EngineConfig(providers=["CPUExecutionProvider"], session_options=opts)
        r = ocr.OnnxReader.__new__(ocr.OnnxReader)
        r._predict = ocr_predictor(det_arch=fast_base(str(det), engine_cfg=cfg),
                                   reco_arch=crnn_vgg16_bn(str(reco), engine_cfg=cfg), assume_straight_pages=True,
                                   straighten_pages=False, detect_orientation=False, detect_language=False)
        r._second = recognition_predictor(parseq(str(second), engine_cfg=cfg))
        r._first = recognition_predictor(crnn_vgg16_bn(str(reco), engine_cfg=cfg))
        self._r = r
        from importlib.metadata import version

        self.version = f"onnxtr {version('onnxtr')} doublecheck.mask.ocr.OnnxReader tiles"
        self.settings = {"threads": ocr.THREADS, "page_width": ocr.PAGE_WIDTH, "tile": ocr.TILE,
                         "overlap": ocr.OVERLAP, "second_read_min": ocr.SECOND_READ_MIN}

    def read(self, arr) -> tuple[list[dict[str, object]], object]:
        import numpy as np
        from PIL import Image

        ocr, r = self._ocr, self._r
        img = Image.fromarray(arr)
        scale = 1.0
        if img.width > ocr.PAGE_WIDTH:
            scale = img.width / ocr.PAGE_WIDTH
            img = img.convert("L").resize((ocr.PAGE_WIDTH, round(img.height / scale)))
        page = np.asarray(img.convert("RGB"))
        height, width = page.shape[:2]
        items: list[dict[str, object]] = []
        for y0, (top, bottom) in ocr._cores(height):
            for x0, (left, right) in ocr._cores(width):
                tile = page[y0: y0 + ocr.TILE, x0: x0 + ocr.TILE]
                h, w = tile.shape[:2]
                doc = r._predict([tile])
                got: list[list[object]] = []
                boxes: list[tuple[float, float, float, float]] = []
                for block in doc.pages[0].blocks:
                    for line in block.lines:
                        for word in line.words:
                            (ax, ay), (bx, by) = word.geometry
                            boxes.append((ax, ay, bx, by))
                            cx, cy = x0 + (ax + bx) / 2 * w, y0 + (ay + by) / 2 * h
                            if left <= cx < right and top <= cy < bottom:
                                got.append([cy, cx, (by - ay) * h, word.value, float(word.confidence),
                                            (ax, ay, bx, by)])
                r._trim_reads(tile, got, boxes)
                r._second_reads(tile, got)
                for g in got:
                    ax, ay, bx, by = g[5]
                    items.append({"text": str(g[3]), "conf": round(float(g[4]), 4),
                                  "box": [round((x0 + ax * w) * scale, 1), round((y0 + ay * h) * scale, 1),
                                          round((x0 + bx * w) * scale, 1), round((y0 + by * h) * scale, 1)]})
        return items, None


class Rapid:
    name: Final = "rapidocr"

    def __init__(self) -> None:
        try:
            import rapidocr
        except ImportError as e:
            raise ImportError("RapidOCR is not installed in this Python; run `uv sync` in the program's folder "
                              "(pyproject.toml lists rapidocr)") from e

        root = Path(rapidocr.__file__).parent / "models"
        for f, want in RAPID_SHA.items():
            if sha256(root / f) != want:
                raise ValueError(f"RapidOCR model differs from its recorded sha256: {f}")
        from rapidocr import RapidOCR

        params = {"Global.max_side_len": 3300, "Global.log_level": "warning", "Global.text_score": 0.5,
                  "Det.model_path": str(root / "PP-OCRv6_det_small.onnx"),
                  "Rec.model_path": str(root / "PP-OCRv6_rec_small.onnx"),
                  "Cls.model_path": str(root / "ch_ppocr_mobile_v2.0_cls_mobile.onnx"),
                  "EngineConfig.onnxruntime.intra_op_num_threads": THREADS,
                  "EngineConfig.onnxruntime.inter_op_num_threads": 1}
        self._engine = RapidOCR(params=params)
        self.version = f"rapidocr {rapidocr.__version__ if hasattr(rapidocr, '__version__') else '3.10.0'} PP-OCRv6 small"
        self.settings = {k: v for k, v in params.items() if not k.endswith("model_path")}

    def read(self, arr) -> tuple[list[dict[str, object]], object]:
        import numpy as np

        res = self._engine(np.ascontiguousarray(arr[:, :, ::-1]))
        items: list[dict[str, object]] = []
        raw: list[dict[str, object]] = []
        if res.boxes is not None and res.txts is not None:
            for quad, txt, sc in zip(res.boxes, res.txts, res.scores):
                xs = [float(p[0]) for p in quad]
                ys = [float(p[1]) for p in quad]
                box = [min(xs), min(ys), max(xs), max(ys)]
                raw.append({"text": str(txt), "box": [round(v, 1) for v in box], "conf": round(float(sc), 4)})
                items += split_line(str(txt), box, round(float(sc), 4))
        return items, raw


class OCRia:

    name: Final = "ocria"

    def __init__(self, models: Path | None = None, dpi: float = 300.0) -> None:
        models = Path(models) if models is not None else scan_home.ocria_dir()
        gone = [f for f in OCRIA_SHA if not (models / f).is_file()]
        if gone:
            raise FileNotFoundError("OCRia cannot start: " + scan_home.MISSING + f"; missing: {len(gone)} file(s), "
                                    f"the first is {gone[0]}")
        for f, want in OCRIA_SHA.items():
            if sha256(models / f) != want:
                raise ValueError(f"OCRia was not started: its model file {f} differs from its recorded sha256, so it is "
                                 "not the model that was checked")
        os.environ[scan_home.LITEPARSE_SETTING] = str(models.parent)
        from importlib.metadata import version

        try:
            have = version("liteparse")
        except Exception as e:
            raise ImportError("OCRia cannot start: liteparse is not installed in this Python (pyproject.toml lists "
                              "liteparse; run `uv sync` in the program's folder)") from e
        if have != LITEPARSE_VERSION:
            raise ValueError(f"OCRia was not started: liteparse {have} is installed and the checked one is {LITEPARSE_VERSION}")
        from liteparse import LiteParse

        self._lp = LiteParse(ocr_backend="ocria-nano", output_format="json", quiet=True, num_workers=THREADS)
        self.dpi = dpi
        self.version = f"liteparse {have} ocria-nano 1.5.0 (HF llamaindex/OCRia-nano ed2c3847a05b3e3294244d3efa2b027dcdae8c02)"
        self.settings = {"ocr_backend": "ocria-nano", "output_format": "json", "num_workers": THREADS, "device": "cpu",
                         "input": "PNG bytes of the picture, pHYs = its dpi", "files_checked": len(OCRIA_SHA)}

    def read(self, arr) -> tuple[list[dict[str, object]], object]:
        import io

        from PIL import Image

        h, w = arr.shape[0], arr.shape[1]
        buf = io.BytesIO()
        Image.fromarray(arr).save(buf, format="PNG", dpi=(self.dpi, self.dpi), compress_level=1)
        res = self._lp.parse(buf.getvalue())
        items: list[dict[str, object]] = []
        raw: list[dict[str, object]] = []
        for pg in res.pages:
            sx, sy = w / float(pg.width or 1), h / float(pg.height or 1)
            for it in pg.text_items:
                box = [it.x * sx, it.y * sy, (it.x + it.width) * sx, (it.y + it.height) * sy]
                conf = None if it.confidence is None else round(float(it.confidence), 4)
                raw.append({"text": it.text, "box": [round(v, 1) for v in box], "conf": conf})
                items += split_line(str(it.text), box, conf)
        return items, raw


def engine(name: str):
    return {"doctr": DocTR, "doctr-tiled": DocTRTiled, "rapidocr": Rapid, "ocria": OCRia}[name]()


__all__ = ["DocTR", "NetworkRefused", "OCRia", "Rapid", "engine", "no_network", "sha256", "split_line"]
