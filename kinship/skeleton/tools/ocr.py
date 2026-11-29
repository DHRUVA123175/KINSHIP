"""Local Tesseract OCR tool."""

from __future__ import annotations

import asyncio
import hashlib
import io
from collections.abc import Mapping
from typing import cast

import pytesseract
from PIL import Image
from pydantic import JsonValue

from kinship.skeleton.contracts import JsonObject, SideEffect, Tool
from kinship.skeleton.tools.base import RealToolBase


class OCRTool(RealToolBase):
    """Extract text and bounding boxes locally without sending documents to an API."""

    async def extract_text(self, image_bytes: bytes, lang: str = "eng") -> JsonObject:
        def run() -> JsonObject:
            image = Image.open(io.BytesIO(image_bytes))
            data = cast(
                "dict[str, list[object]]",
                pytesseract.image_to_data(image, lang=lang, output_type=pytesseract.Output.DICT),  # type: ignore[reportUnknownMemberType]  # pytesseract stubs are incomplete
            )
            text = pytesseract.image_to_string(image, lang=lang)  # type: ignore[reportUnknownMemberType]  # pytesseract stubs are incomplete
            boxes: list[JsonObject] = [
                {
                    "text": str(word),
                    "confidence": float(conf) if isinstance(conf, (int, float, str)) else 0.0,
                    "left": int(left) if isinstance(left, (int, str)) else 0,
                    "top": int(top) if isinstance(top, (int, str)) else 0,
                    "width": int(width) if isinstance(width, (int, str)) else 0,
                    "height": int(height) if isinstance(height, (int, str)) else 0,
                }
                for word, conf, left, top, width, height in zip(
                    data["text"],
                    data["conf"],
                    data["left"],
                    data["top"],
                    data["width"],
                    data["height"],
                    strict=True,
                )
                if str(word).strip()
            ]
            return cast(
                "JsonObject",
                {
                    "text": text,
                    "bounding_boxes": cast("list[JsonValue]", boxes),
                    "image_sha256": hashlib.sha256(image_bytes).hexdigest(),
                    "lang": lang,
                },
            )

        return await asyncio.to_thread(run)

    async def extract_structured(
        self, image_bytes: bytes, schema: Mapping[str, object]
    ) -> JsonObject:
        result = await self.extract_text(image_bytes)
        return cast("JsonObject", {"schema": dict(schema), "document": result})

    async def invoke(self, arguments: JsonObject) -> JsonObject:
        pasted = arguments.get("pasted_text")
        if isinstance(pasted, str):
            return {"text": pasted, "bounding_boxes": [], "confidence": 1.0}
        blob = arguments.get("image_bytes")
        if not isinstance(blob, str):
            raise ValueError("ocr_document mock/real tool expects pasted_text or image_bytes")
        return await self.extract_text(blob.encode())

    def as_tool(self) -> Tool:
        return self.wrap(
            name="ocr_document",
            description="Extract text and bounding boxes from a stored document image.",
            input_schema={"type": "object"},
            output_schema={"type": "object"},
            side_effect=SideEffect.READ,
            handler=self.invoke,
            apps=("b_post_discharge",),
            timeout_seconds=60.0,
        )
