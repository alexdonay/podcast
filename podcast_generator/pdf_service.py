import logging
from pathlib import Path

import fitz
import pytesseract
from PIL import Image

logger = logging.getLogger(__name__)


def extract_pdf_text(pdf_path: Path, ocr_language: str = "por+eng") -> str:
    """Extrai texto incorporado e aplica OCR nas páginas escaneadas."""
    page_texts: list[str] = []
    logger.info("Abrindo PDF %s", pdf_path.name)
    with fitz.open(pdf_path) as document:
        if document.is_encrypted:
            raise ValueError("O PDF está protegido por senha e não pode ser lido.")

        logger.info("PDF aberto: %d página(s)", len(document))
        for number, page in enumerate(document, start=1):
            text = page.get_text("text").strip()
            if len(text) < 40:
                logger.info("Página %d: executando OCR (%s)", number, ocr_language)
                pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
                try:
                    text = pytesseract.image_to_string(image, lang=ocr_language).strip()
                except pytesseract.TesseractNotFoundError as exc:
                    raise RuntimeError(
                        "O Tesseract OCR não foi encontrado. Instale o Tesseract e os "
                        "dados dos idiomas configurados em OCR_LANGUAGE."
                    ) from exc
                logger.info("Página %d: OCR terminou com %d caracteres", number, len(text))
            else:
                logger.info("Página %d: %d caracteres de texto extraídos", number, len(text))
            if text:
                page_texts.append(f"[Página {number}]\n{text}")

    result = "\n\n".join(page_texts).strip()
    if not result:
        raise ValueError("Não foi possível extrair texto do PDF.")
    return result
