"""Document intelligence: summarising, OCR text extraction and image understanding.

OCR uses Tesseract through ``pytesseract`` when it is installed. If the binary is
missing the tool says exactly what to install instead of returning fake text.
"""
from __future__ import annotations

import base64
from pathlib import Path
from typing import Any, Dict, List

from ..security.permissions import ToolPermissionError, ToolSpec

SUMMARY_PROMPT = (
    "Summarise the following document for the user. Lead with a one-sentence "
    "overview, then 3-6 concise bullet points of the key facts, then any action "
    "items or numbers that matter. Be accurate and do not invent details.\n\n"
)


def tool_ocr_image(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    path = ctx.permissions.resolve_path(str(args.get("path") or ""), mode="read", must_exist=True)
    if path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"):
        raise ToolPermissionError("OCR works on image files (png, jpg, bmp, tiff, webp).")
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        return {
            "status": "error",
            "summary": (
                "OCR needs pytesseract and Pillow, plus the Tesseract binary. "
                "Windows: winget install UB-Mannheim.TesseractOCR then pip install pytesseract pillow."
            ),
            "data": {"path": str(path)},
        }
    try:
        text = pytesseract.image_to_string(Image.open(path)).strip()
    except Exception as exc:
        return {
            "status": "error",
            "summary": f"OCR failed: {exc}. Make sure the Tesseract binary is installed and on PATH.",
            "data": {"path": str(path)},
        }
    if not text:
        return {
            "status": "error",
            "summary": f"I found no readable text in {path.name}.",
            "data": {"path": str(path), "text": ""},
        }
    return {
        "summary": f"Extracted {len(text)} characters of text from {path.name}.",
        "data": {"path": str(path), "text": text},
    }


async def tool_summarize_document(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    path = ctx.permissions.resolve_path(str(args.get("path") or ""), mode="read", must_exist=True)
    if path.suffix.lower() == ".pdf":
        from .files import tool_read_pdf

        extracted = tool_read_pdf({"path": str(path)}, ctx)
    else:
        from .files import tool_read_text_file

        extracted = tool_read_text_file({"path": str(path), "max_chars": 30000}, ctx)
    text = (extracted.get("data") or {}).get("text") or ""
    if not text.strip():
        return {
            "status": "error",
            "summary": extracted.get("summary") or f"I could not extract text from {path.name}.",
            "data": {"path": str(path)},
        }
    if ctx.router is None:
        return {
            "status": "error",
            "summary": "No AI provider is available to summarise this document.",
            "data": {"path": str(path)},
        }
    try:
        summary, info = await ctx.router.complete(
            [{"role": "user", "content": SUMMARY_PROMPT + text[:24000]}],
            system=ctx.settings_manager.get().personality,
        )
    except Exception as exc:
        return {
            "status": "error",
            "summary": (
                f"I extracted the text from {path.name} but no AI provider could summarise it "
                f"({exc}). Configure Gemini, an OpenAI-compatible endpoint, or Ollama in Settings."
            ),
            "data": {"path": str(path), "text_chars": len(text)},
        }
    return {
        "summary": summary,
        "data": {
            "path": str(path),
            "summary": summary,
            "provider": info.get("provider"),
            "online": info.get("online"),
            "text_chars": len(text),
        },
    }


async def tool_analyze_image(args: Dict[str, Any], ctx) -> Dict[str, Any]:
    """Vision: describe or read an image using a multimodal provider."""
    raw_path = args.get("path")
    image_bytes: bytes
    if raw_path:
        path = ctx.permissions.resolve_path(str(raw_path), mode="read", must_exist=True)
        image_bytes = path.read_bytes()
        label = path.name
    else:
        b64 = str(args.get("image_base64") or "")
        if not b64:
            raise ToolPermissionError("Give me an image path or base64 image data.")
        image_bytes = base64.b64decode(b64.split(",")[-1])
        label = "uploaded image"
    question = str(args.get("question") or "Describe this image in detail and read any visible text.")
    if ctx.router is None:
        return {"status": "error", "summary": "No AI provider available for vision.", "data": {}}
    from ..ai.providers import Image

    try:
        answer, info = await ctx.router.complete(
            [{"role": "user", "content": question}],
            system=ctx.settings_manager.get().personality,
            images=[Image(data=image_bytes, mime=args.get("mime") or "image/png")],
        )
    except Exception as exc:
        return {
            "status": "error",
            "summary": (
                "Image understanding needs a multimodal provider (Gemini or a vision-capable "
                f"OpenAI-compatible/Ollama model). Details: {exc}"
            ),
            "data": {"label": label},
        }
    return {
        "summary": answer,
        "data": {"label": label, "answer": answer, "provider": info.get("provider")},
    }


def specs() -> List[ToolSpec]:
    return [
        ToolSpec(
            name="ocr_image",
            description="Extract text from an image using local OCR (Tesseract).",
            handler=tool_ocr_image,
            params={"path": "string"},
            category="documents",
            read_only=True,
        ),
        ToolSpec(
            name="summarize_document",
            description="Read a PDF or text file and summarise it with the configured AI provider.",
            handler=tool_summarize_document,
            params={"path": "string"},
            category="documents",
            read_only=True,
        ),
        ToolSpec(
            name="analyze_image",
            description="Understand an image or screenshot (vision model), optionally answering a question about it.",
            handler=tool_analyze_image,
            params={"path": "string?", "image_base64": "string?", "question": "string?", "mime": "string?"},
            category="documents",
            read_only=True,
        ),
    ]
