"""
Document Summary Assistant - Backend
=====================================

A single-endpoint FastAPI service that:
  1. Accepts a PDF or image upload
  2. Extracts its text (native PDF text layer, or OCR via Tesseract for
     scanned PDFs / images)
  3. Sends the extracted text to a Groq-hosted LLM to produce a
     length-controlled summary, key points, and suggested next actions
  4. Returns everything as JSON for the frontend to render

Run locally:
    uvicorn main:app --reload

Required environment variable:
    GROQ_API_KEY   -> get a free key at https://console.groq.com
"""

import json
import os
import re
import tempfile
import time
from typing import Optional

import fitz  # PyMuPDF
import pytesseract
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pdf2image import convert_from_path
from PIL import Image, ImageOps

load_dotenv()

try:
    from groq import Groq
except ImportError:  # pragma: no cover
    Groq = None

# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------

MAX_FILE_SIZE_BYTES = 15 * 1024 * 1024  # 15 MB
ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg"}
GROQ_MODEL = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
FRONTEND_ORIGIN = os.environ.get("FRONTEND_ORIGIN", "*")

LENGTH_SPECS = {
    "short": "2-3 sentences (roughly 50-75 words). Only the core idea.",
    "medium": "1-2 short paragraphs (roughly 150-200 words). Main points plus context.",
    "long": "3-4 paragraphs (roughly 300-400 words). Main points, context, and supporting detail.",
}

# --------------------------------------------------------------------------
# App setup
# --------------------------------------------------------------------------

app = FastAPI(title="Document Summary Assistant API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_ORIGIN] if FRONTEND_ORIGIN != "*" else ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health():
    return {"status": "ok"}


# --------------------------------------------------------------------------
# Text extraction
# --------------------------------------------------------------------------

def extract_pdf_text(path: str) -> tuple[str, bool, int]:
    """Try the PDF's native text layer first. Returns (text, likely_scanned, page_count)."""
    doc = fitz.open(path)
    page_count = doc.page_count
    text_parts = [page.get_text() for page in doc]
    doc.close()

    raw_text = "\n".join(text_parts).strip()
    avg_chars_per_page = len(raw_text) / max(page_count, 1)
    # A text-based PDF page almost always yields far more than this per page.
    # A low average signals a scanned/image-only PDF with no real text layer.
    likely_scanned = avg_chars_per_page < 20
    return raw_text, likely_scanned, page_count


def ocr_pdf(path: str) -> str:
    """Rasterize each page and run Tesseract OCR on it (fallback for scanned PDFs)."""
    images = convert_from_path(path, dpi=200)
    texts = [pytesseract.image_to_string(img) for img in images]
    return "\n".join(texts).strip()


def extract_image_text(path: str) -> str:
    """Run Tesseract OCR on an uploaded image, with light preprocessing for accuracy."""
    img = Image.open(path)
    img = ImageOps.exif_transpose(img)  # respect phone-camera orientation
    img = ImageOps.grayscale(img)
    return pytesseract.image_to_string(img).strip()


# --------------------------------------------------------------------------
# Summarization (Groq)
# --------------------------------------------------------------------------

def parse_json_response(raw: str) -> dict:
    """LLMs sometimes wrap JSON in code fences or add stray text. Recover the object."""
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\n?", "", cleaned)
        cleaned = re.sub(r"```$", "", cleaned).strip()
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not match:
            raise ValueError("The model did not return valid JSON.")
        data = json.loads(match.group(0))

    data.setdefault("summary", "")
    data.setdefault("key_points", [])
    data.setdefault("suggested_actions", [])
    return data


def summarize_with_groq(text: str, length: str) -> dict:
    if not os.environ.get("GROQ_API_KEY"):
        raise RuntimeError("GROQ_API_KEY is not set on the server.")
    if Groq is None:
        raise RuntimeError("The 'groq' package is not installed.")

    client = Groq(api_key=os.environ["GROQ_API_KEY"])
    truncated = text[:12000]  # stay comfortably within the model's context window

    prompt = f"""Summarize the document text below.

Length requirement: {LENGTH_SPECS[length]}

Return ONLY a JSON object with exactly these keys, nothing else:
- "summary": string following the length requirement above
- "key_points": array of 4 to 6 short strings, the main ideas or facts in the document
- "suggested_actions": array of 2 to 3 short strings suggesting practical next steps,
  improvements, or follow-ups implied by the document's content

Document text:
\"\"\"
{truncated}
\"\"\"
"""

    completion = client.chat.completions.create(
        model=GROQ_MODEL,
        messages=[
            {
                "role": "system",
                "content": (
                    "You are a precise document analyst. You always respond with a single "
                    "valid JSON object and nothing else - no markdown, no code fences, no commentary."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        temperature=0.3,
        max_tokens=1500,
    )

    raw = completion.choices[0].message.content.strip()
    return parse_json_response(raw)


# --------------------------------------------------------------------------
# Main endpoint
# --------------------------------------------------------------------------

@app.post("/api/process")
async def process_document(file: UploadFile = File(...), length: str = Form("medium")):
    if length not in LENGTH_SPECS:
        raise HTTPException(400, "length must be one of: short, medium, long")

    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            400, f"Unsupported file type '{ext or 'unknown'}'. Upload a PDF, PNG, or JPG."
        )

    contents = await file.read()
    if len(contents) == 0:
        raise HTTPException(400, "The uploaded file is empty.")
    if len(contents) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(400, "File is too large. Max size is 15 MB.")

    start = time.time()
    tmp_path: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
            tmp.write(contents)
            tmp_path = tmp.name

        used_ocr = False
        if ext == ".pdf":
            raw_text, likely_scanned, _ = extract_pdf_text(tmp_path)
            if likely_scanned or len(raw_text) < 30:
                raw_text = ocr_pdf(tmp_path)
                used_ocr = True
        else:
            raw_text = extract_image_text(tmp_path)
            used_ocr = True

        if not raw_text or len(raw_text.strip()) < 10:
            raise HTTPException(
                422,
                "Couldn't extract readable text from this file. Try a clearer scan or a "
                "text-based PDF.",
            )

        try:
            result = summarize_with_groq(raw_text, length)
        except Exception as e:
            raise HTTPException(502, f"Summary generation failed: {e}")

        elapsed_ms = int((time.time() - start) * 1000)

        return {
            "filename": file.filename,
            "used_ocr": used_ocr,
            "word_count": len(raw_text.split()),
            "extracted_text_preview": raw_text[:800] + ("..." if len(raw_text) > 800 else ""),
            "summary": result["summary"],
            "key_points": result["key_points"],
            "suggested_actions": result["suggested_actions"],
            "length": length,
            "processing_time_ms": elapsed_ms,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"Something went wrong while processing this file: {e}")
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)