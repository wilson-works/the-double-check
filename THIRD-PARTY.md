# What Double Check is built from

Double Check's own code is MIT (`LICENSE`). Everything else it uses is listed here, with its license as its own publisher
states it. Each one may be used free of charge, as long as its terms are kept.

## In this folder

| Part | Where it is | License |
|---|---|---|
| English word list, made from SCOWL by Kevin Atkinson | `doublecheck/reader/privacy/names/words.txt.gz`, `words_lower.txt.gz` | SCOWL's own permissive license, kept in `NOTICE-SCOWL.txt` beside the lists |
| First and last names, from the US Census Bureau (1990 first names, 2000 surnames) | `first.txt.gz`, `last.txt.gz`, `last_strong.txt.gz` in the same folder | Public domain (a work of the US government) |
| Well-known shops and banks | `merchants.txt` in the same folder | Ours, MIT; written by hand |
| The page's typefaces: Sora, Archivo, Oswald, Atkinson Hyperlegible Next and Atkinson Hyperlegible Mono | `doublecheck/app/page/fonts` | SIL Open Font License 1.1, one `OFL-` file for each in the same folder |

## Installed by `requirements.txt` (not in this folder)

| Package | Version | License |
|---|---|---|
| openpyxl | 3.1.5 | MIT |
| et_xmlfile | 2.0.0 | MIT |
| pypdf | 6.21.2 | BSD-3-Clause |
| pypdfium2 | 5.14.0 | BSD-3-Clause and Apache-2.0; it carries Google's PDFium (BSD-3-Clause, with parts under their own permissive licenses, shipped in the package) |
| xlrd | 2.0.2 | BSD-3-Clause |
| defusedxml | 0.7.1 | Python Software Foundation License |
| pillow | 13.0.0 | MIT-CMU |
| rapidocr | 3.10.0 | Apache-2.0; it carries Baidu's PP-OCR reading models (Apache-2.0) |
| onnxruntime | 1.31.0 | MIT; the parts inside it are listed in its own `ThirdPartyNotices.txt` |
| opencv-python-headless | 5.0.0.93 | Apache-2.0; it carries FFmpeg (LGPL-2.1) and others, listed in its own `LICENSE-3RD-PARTY.txt` |
| numpy | 2.5.4 | BSD-3-Clause; it carries OpenBLAS (BSD-3-Clause) and the GCC runtime (GPL-3.0 with the GCC runtime exception) |
| shapely | 2.2.0 | BSD-3-Clause; it carries GEOS (LGPL-2.1) |
| pyclipper | 1.4.0 | MIT |
| omegaconf | 2.4.0 | BSD-3-Clause |
| PyYAML | 6.0.5 | MIT |
| requests | 2.34.2 | Apache-2.0 |
| urllib3 | 2.8.1 | MIT |
| idna | 3.22 | BSD-3-Clause |
| charset-normalizer | 3.5.3 | MIT |
| certifi | 2026.11.20 | MPL-2.0 |
| tqdm | 4.70.2 | MPL-2.0 and MIT |
| colorlog | 6.12.0 | MIT |
| colorama | 0.4.6 | BSD-3-Clause |
| six | 1.17.0 | MIT |
| flatbuffers | 26.12.11 | Apache-2.0 |
| protobuf | 7.37.1 | BSD-3-Clause |
| packaging | 26.4 | Apache-2.0 or BSD-2-Clause |
| liteparse | 2.23.3 | Apache-2.0 |

FFmpeg, GEOS, certifi and tqdm are used as their publishers ship them, unchanged, and none of them is in this folder.

## Downloaded from its maker, only when you ask for it (not in this folder)

| Part | Version | License |
|---|---|---|
| Qwen3-VL-4B-Instruct, Q4_K_M, and its picture part (`mmproj`, Q8_0), by the Qwen team at Alibaba | revision 1cd86afb | Apache-2.0 |
| llama.cpp (`llama-server.exe`), which runs it | build b12627 | MIT; its Windows download also carries LLVM's OpenMP library (Apache-2.0 with LLVM exceptions) |
| OCRia-nano, by LlamaIndex | 1.5.0, revision ed2c3847 | The [OCRia-nano model license](https://huggingface.co/llamaindex/OCRia-nano/blob/main/LICENSE), which is not an open source license. Read it before you add the reader |
| onnxruntime, by Microsoft, which runs OCRia-nano | 1.31.1 | MIT |

Python itself is under the Python Software Foundation License.
