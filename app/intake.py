from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Literal

from PIL import Image

from app.config import MAX_UPLOAD_BYTES


SourceType = Literal["digital", "scanned", "photo", "handwritten"]
SOURCE_TYPES = ("digital", "scanned", "photo", "handwritten")
IMAGE_FORMATS = {".png": ("PNG", "image/png"), ".jpg": ("JPEG", "image/jpeg"),
                 ".jpeg": ("JPEG", "image/jpeg")}


@dataclass(frozen=True)
class Document:
    id: str
    source_type: SourceType
    text: str | None = None
    image_bytes: bytes | None = None
    mime: str = "text/plain"


class IntakeError(Exception):
    def __init__(self, reason: str, status_code: int = 400):
        super().__init__(reason)
        self.status_code = status_code


def ingest(document_id: str, filename: str, data: bytes, source_type: SourceType) -> Document:
    if len(data) > MAX_UPLOAD_BYTES:
        raise IntakeError("FILE_TOO_LARGE: Upload a file up to 5 MB.", 413)
    extension = Path(filename).suffix.lower()
    if extension in IMAGE_FORMATS:
        expected_format, mime = IMAGE_FORMATS[extension]
        try:
            with Image.open(BytesIO(data), formats=[expected_format]) as image:
                if image.width * image.height > 20_000_000:
                    raise IntakeError("IMAGE_TOO_LARGE: Use an image up to 20 megapixels.")
                image.load()
        except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
            raise IntakeError("INVALID_IMAGE: The file is not a readable PNG or JPEG.") from None
        return Document(document_id, source_type, image_bytes=data, mime=mime)

    if extension == ".txt":
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise IntakeError("INVALID_TEXT: Upload a UTF-8 text file.") from None
    elif extension == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            raise IntakeError("PDF_DEPENDENCY_MISSING: Install pypdf to read PDFs.", 503) from None
        try:
            reader = PdfReader(BytesIO(data))
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
        except Exception:
            raise IntakeError("INVALID_PDF: Upload a readable, unencrypted PDF.") from None
        if not text.strip():
            raise IntakeError("PDF_NO_TEXT: Upload a PNG or JPEG image of the page.")
    else:
        raise IntakeError("UNSUPPORTED_FILE_TYPE: Upload a TXT, PDF, PNG, or JPG.", 415)
    if not text.strip():
        raise IntakeError("EMPTY_TEXT: The document contains no readable text.")
    return Document(
        document_id, source_type, text=text,
        mime="application/pdf" if extension == ".pdf" else "text/plain",
    )
