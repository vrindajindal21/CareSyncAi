import os
import fitz  # PyMuPDF
from PIL import Image
import json
from typing import List, Dict, Any, Tuple
from app.config import settings

try:
    import pytesseract
except ImportError:
    pytesseract = None

class DocumentParserService:
    @staticmethod
    def validate_file(filename: str, file_bytes: bytes) -> Tuple[bool, str]:
        ext = os.path.splitext(filename)[1].lower()
        if ext not in settings.ALLOWED_EXTENSIONS:
            return False, f"Unsupported file format '{ext}'. Allowed: {', '.join(settings.ALLOWED_EXTENSIONS)}"
        if len(file_bytes) > settings.MAX_UPLOAD_SIZE_BYTES:
            return False, f"File size exceeds maximum allowed limit of {settings.MAX_UPLOAD_SIZE_BYTES // (1024*1024)} MB."
        if len(file_bytes) == 0:
            return False, "File is completely empty (0 bytes)."
        return True, ""

    @staticmethod
    def render_pdf_pages_to_images(file_path: str, document_id: str) -> List[str]:
        """
        Renders each page of the PDF to a PNG image for the side-by-side viewer.
        Returns a list of relative image paths.
        """
        image_paths = []
        doc_render_dir = os.path.join(settings.RENDER_DIR, document_id)
        os.makedirs(doc_render_dir, exist_ok=True)

        ext = os.path.splitext(file_path)[1].lower()
        if ext == ".pdf":
            try:
                pdf_doc = fitz.open(file_path)
                for page_num in range(len(pdf_doc)):
                    page = pdf_doc[page_num]
                    # Render page at 150 DPI for crisp reading
                    pix = page.get_pixmap(dpi=150)
                    out_filename = f"page_{page_num + 1}.png"
                    out_path = os.path.join(doc_render_dir, out_filename)
                    pix.save(out_path)
                    image_paths.append(f"/static/renders/{document_id}/{out_filename}")
                pdf_doc.close()
            except Exception as e:
                # If rendering fails, provide graceful fallback
                print(f"Error rendering PDF pages to images: {e}")
        elif ext in [".png", ".jpg", ".jpeg"]:
            # For direct image uploads, copy or link to render dir
            try:
                img = Image.open(file_path)
                out_filename = f"page_1.png"
                out_path = os.path.join(doc_render_dir, out_filename)
                img.save(out_path, format="PNG")
                image_paths.append(f"/static/renders/{document_id}/{out_filename}")
            except Exception as e:
                print(f"Error preparing image preview: {e}")

        return image_paths

    @staticmethod
    def extract_text_and_blocks(file_path: str) -> Dict[str, Any]:
        """
        Extracts text, page count, and positional text blocks with coordinates.
        Returns:
            {
                "success": bool,
                "error": str or None,
                "page_count": int,
                "full_text": str,
                "pages": [
                    {
                        "page_number": int,
                        "text": str,
                        "blocks": [
                            {"bbox": [x0, y0, x1, y1], "text": str, "lines": [...]}
                        ]
                    }
                ]
            }
        """
        ext = os.path.splitext(file_path)[1].lower()
        if ext == ".pdf":
            return DocumentParserService._parse_pdf(file_path)
        elif ext in [".png", ".jpg", ".jpeg"]:
            return DocumentParserService._parse_image(file_path)
        else:
            return {
                "success": False,
                "error": f"Unsupported extension: {ext}",
                "page_count": 0,
                "full_text": "",
                "pages": []
            }

    @staticmethod
    def _parse_pdf(file_path: str) -> Dict[str, Any]:
        try:
            doc = fitz.open(file_path)
            if doc.is_encrypted:
                return {
                    "success": False,
                    "error": "The PDF is password protected or encrypted. Please upload an unencrypted file.",
                    "page_count": 0,
                    "full_text": "",
                    "pages": []
                }
            if len(doc) == 0:
                return {
                    "success": False,
                    "error": "The PDF contains no pages.",
                    "page_count": 0,
                    "full_text": "",
                    "pages": []
                }

            pages_data = []
            full_text_parts = []

            for page_idx in range(len(doc)):
                page = doc[page_idx]
                page_num = page_idx + 1
                page_text = page.get_text("text").strip()
                
                # Extract text blocks with positional coordinates
                # get_text("blocks") returns tuples: (x0, y0, x1, y1, "text", block_no, block_type)
                raw_blocks = page.get_text("blocks")
                blocks = []
                for b in raw_blocks:
                    if len(b) >= 5 and b[4].strip():
                        blocks.append({
                            "bbox": [round(b[0], 2), round(b[1], 2), round(b[2], 2), round(b[3], 2)],
                            "text": b[4].strip()
                        })

                # If native digital text is essentially empty, attempt OCR on page render
                if not page_text and pytesseract:
                    pix = page.get_pixmap(dpi=150)
                    img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                    ocr_text = pytesseract.image_to_string(img).strip()
                    if ocr_text:
                        page_text = ocr_text
                        blocks.append({
                            "bbox": [0, 0, pix.width, pix.height],
                            "text": ocr_text
                        })

                full_text_parts.append(page_text)
                pages_data.append({
                    "page_number": page_num,
                    "text": page_text,
                    "blocks": blocks
                })

            doc.close()
            combined_text = "\n\n".join(full_text_parts).strip()

            if not combined_text:
                return {
                    "success": False,
                    "error": "Document contains no readable text or supported raster graphics.",
                    "page_count": len(pages_data),
                    "full_text": "",
                    "pages": pages_data
                }

            return {
                "success": True,
                "error": None,
                "page_count": len(pages_data),
                "full_text": combined_text,
                "pages": pages_data
            }
        except Exception as e:
            return {
                "success": False,
                "error": f"Failed to parse PDF: {str(e)}",
                "page_count": 0,
                "full_text": "",
                "pages": []
            }

    @staticmethod
    def _parse_image(file_path: str) -> Dict[str, Any]:
        try:
            img = Image.open(file_path)
            ocr_text = ""
            confidence = 0.5
            if pytesseract:
                try:
                    ocr_text = pytesseract.image_to_string(img).strip()
                except Exception as ocr_err:
                    ocr_text = ""
                    print(f"Tesseract OCR notice: {ocr_err}")

            if not ocr_text:
                return {
                    "success": False,
                    "error": "Could not extract legible text from the uploaded image. Please ensure high contrast and clear lighting.",
                    "page_count": 1,
                    "full_text": "",
                    "pages": []
                }

            return {
                "success": True,
                "error": None,
                "page_count": 1,
                "full_text": ocr_text,
                "pages": [
                    {
                        "page_number": 1,
                        "text": ocr_text,
                        "blocks": [{"bbox": [0, 0, img.width, img.height], "text": ocr_text}]
                    }
                ]
            }
        except Exception as e:
            return {
                "success": False,
                "error": f"Failed to process image: {str(e)}",
                "page_count": 0,
                "full_text": "",
                "pages": []
            }
