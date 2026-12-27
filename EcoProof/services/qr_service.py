"""QR code generation helper for EcoProof batch verification links."""

from __future__ import annotations

import io
import qrcode


def generate_qr_png_bytes(target_url: str, box_size: int = 8, border: int = 2) -> bytes:
    """Return PNG bytes encoding `target_url`."""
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
    png_bytes = buffer.getvalue()
    buffer.close()
    return png_bytes
