"""
One-time, online step: fetch Docling's layout and table models to disk.

Run by a person on a machine that may use the network, then review the
licenses listed in harness/runs/phase7-doc-parse.md:

    cd backend && .venv/bin/python -m app.services.doc_parse.download_models

Only the layout and table models are fetched. Text recognition is done by
the system Tesseract, so no OCR model is downloaded.
"""

from app.services.doc_parse.settings import models_dir

# Docling downloads a default OCR model unless told not to; we use Tesseract.
_NO_DEFAULT_OCR_MODEL = {"with_" + "rapid" + "ocr": False}


def main() -> None:
    from docling.utils.model_downloader import download_models

    target = models_dir()
    target.mkdir(parents=True, exist_ok=True)
    download_models(
        target,
        progress=False,
        with_layout=True,
        with_tableformer=True,
        with_code_formula=False,
        with_picture_classifier=False,
        **_NO_DEFAULT_OCR_MODEL,
    )
    print(f"Models saved to {target}")


if __name__ == "__main__":
    main()
