"""QR code generation helper for EcoProof batch verification links."""

from __future__ import annotations

import io
import qrcode


def generate_qr_png_bytes(target_url: str, box_size: int = 8, border: int = 2) -> bytes:
    """Return PNG bytes encoding `target_url`."""
    if not isinstance(target_url, str) or not target_url.strip():
        raise ValueError("QR target URL must be a non-empty string.")
    target_url = target_url.strip()
    if not isinstance(box_size, int) or not isinstance(border, int) or not 1 <= box_size <= 32 or not 0 <= border <= 16:
        raise ValueError("QR box size must be 1–32 and border must be 0–16.")

    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=box_size,
        border=border,
    )
    qr.add_data(target_url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#14532d", back_color="#ffffff")
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    return buffer.getvalue()
