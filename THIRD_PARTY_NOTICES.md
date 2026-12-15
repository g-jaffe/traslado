# Third-party software in Traslado

Traslado's own code is in `app/`, `packaging/` and `tests/`. It is built on the software below, each part under
its own licence. This file is a summary. The licence texts themselves are gathered from the installed packages
when an installer is built (`packaging/collect_licenses.py`) and shipped inside the app, in the folder this file
is in; `INDEX.txt` there lists the exact versions. In the app: Settings > Open-source licences.

The licence named for each package is the one the package declares. This list is not legal advice.

## In the source repository

| Part | Licence | From |
|---|---|---|
| `app/models/text_det.onnx`, the text detection network of PP-OCRv4, unchanged | Apache-2.0 | PaddleOCR (Baidu), in the ONNX form distributed with RapidOCR. See `app/models/NOTICE.txt` |
| `app/models/text_cls.onnx`, the text direction classifier of PaddleOCR (mobile v2.0), unchanged | Apache-2.0 | PaddleOCR (Baidu), in the ONNX form distributed with RapidOCR. See `app/models/NOTICE.txt` |

Nothing else by a third party is stored in the repository: no fonts and no JavaScript libraries.

## Added when an installer is built

| Part | Licence it declares | Used for |
|---|---|---|
| Python | Python Software Foundation License | the language the app is written in |
| llama.cpp (`llama-server` and its libraries, official release build) | MIT | running the model. Its licence file is in the app's `llama` folder |
| Flask, Werkzeug, Jinja2, MarkupSafe, itsdangerous, click | BSD-3-Clause | the local server behind the window |
| blinker | MIT | used by Flask |
| pywebview, with bottle, proxy-tools and typing-extensions | BSD-3-Clause; MIT; MIT; PSF-2.0 | the window |
| pyobjc (macOS only) | MIT | used by pywebview |
| pythonnet, clr-loader (Windows only) | MIT | used by pywebview |
| Pillow | MIT-CMU | images |
| pi-heif, with libheif and libde265 | BSD-3-Clause; LGPL-3.0 (the two libraries) | reading iPhone photos (HEIC). Reading only: no encoder is included |
| pypdfium2, with PDFium | BSD-3-Clause or Apache-2.0; PDFium's own licences | reading PDFs |
| python-docx, with lxml | MIT; BSD-3-Clause | Word export |
| fpdf2, with fontTools | LGPL-3.0-only; MIT | searchable PDF export |
| NumPy | BSD-3-Clause (with parts under 0BSD, MIT, Zlib, CC0-1.0) | arithmetic on images |
| ONNX Runtime, with flatbuffers, protobuf and packaging | MIT; Apache-2.0; BSD-3-Clause; Apache-2.0 or BSD-2-Clause | running the text detector |
| certifi | MPL-2.0 | certificates for the downloads |
| PyInstaller's bootloader | GPL-2.0-or-later with an exception that allows it to be shipped in programs under any licence | starting the packaged app |

The LGPL parts (fpdf2, libheif, libde265) are used unchanged, as separate files inside the app that can be
replaced with other builds of the same libraries. Their source is at the addresses in `INDEX.txt`.

## Not included: downloaded by each person

The models are not part of the repository or the installers. The app downloads them from Hugging Face when asked,
and each comes under its own licence, shown on its page there:

- the default transcription model (see `app/download.py` for the exact files);
- the default embedding model for search by meaning (see `app/embed.py`).
