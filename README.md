# Document Summary Assistant

Upload a PDF or a scanned image → get back a summary, key points, and suggested next steps.

Live app: https://prismatic-snickerdoodle-7c282b.netlify.app
API docs: https://document-summary-assistant-gel0.onrender.com/docs

> First request may take 30-60s to wake up (free tier backend spins down when idle).

## What it does

- Upload a PDF or image (PNG/JPG, up to 15 MB)
- Extracts text — native PDF parsing, with automatic OCR fallback for scans/images
- Summarizes it (short / medium / long) using Groq's LLM
- Returns key points + a few suggested next steps

## Stack

- **Backend:** FastAPI · PyMuPDF · Tesseract OCR · Groq (`openai/gpt-oss-120b`)
- **Frontend:** plain HTML/CSS/JS, no framework
- **Hosted on:** Render (backend, Docker) · Netlify (frontend)

## Run locally

```bash
git clone https://github.com/MK8909/document-summary-assistant.git
cd document-summary-assistant/backend
python -m venv venv && source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env   # add your free Groq API key from console.groq.com
uvicorn main:app --reload
```

Open `frontend/index.html` in a browser, or serve it: `python -m http.server 5500` (from the `frontend/` folder).

Needs Tesseract + Poppler installed locally (already handled by the Dockerfile in production):
- macOS: `brew install tesseract poppler`
- Ubuntu: `sudo apt-get install tesseract-ocr poppler-utils`
- Windows: install both, add to PATH

