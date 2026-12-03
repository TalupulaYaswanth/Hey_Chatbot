"""Programmatic Hey Chatbot logo and circular user avatar renderer."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps


def parse_hex_rgb(hex_color: str, fallback: tuple[int, int, int] = (16, 185, 129)) -> tuple[int, int, int]:
    cleaned = (hex_color or "").strip().lstrip("#")
    if len(cleaned) != 6:
        return fallback
    try:
        return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))
    except ValueError:
        return fallback


def render_logo_image(size: int = 96, accent_hex: str = "#10B981") -> Image.Image:
    """Render the Hey Chatbot squircle + soundwave orb logo tinted with accent color."""
    ar, ag, ab = parse_hex_rgb(accent_hex)
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = max(2, size // 24)
    radius = max(8, size // 4)
    draw.rounded_rectangle(
        (pad, pad, size - pad, size - pad),
        radius=radius,
        fill=(15, 23, 42, 255),
        outline=(51, 65, 85, 255),
        width=max(1, size // 48),
    )

    ring_margin = int(size * 0.20)
    draw.ellipse(
        (ring_margin, ring_margin, size - ring_margin, size - ring_margin),
        fill=(ar, ag, ab, 45),
        outline=(ar, ag, ab, 220),
        width=max(2, size // 36),
    )

    bar_specs = [
        (0.32, 0.20, (ar, ag, ab, 255)),
        (0.41, 0.34, (ar, ag, ab, 255)),
        (0.50, 0.46, (255, 255, 255, 255)),
        (0.59, 0.32, (56, 189, 248, 255)),
        (0.68, 0.18, (56, 189, 248, 255)),
    ]
    bar_w = max(3, int(size * 0.055))
    center_y = size // 2
    for x_frac, h_frac, color in bar_specs:
        cx = int(size * x_frac)
        half_h = max(4, int((size * h_frac) / 2))
        draw.rounded_rectangle(
            (cx - bar_w // 2, center_y - half_h, cx + bar_w // 2, center_y + half_h),
            radius=bar_w // 2,
            fill=color,
        )

    return img


def render_circular_avatar(
    avatar_path: str | Path | None,
    display_name: str,
    size: int = 56,
    accent_hex: str = "#10B981",
) -> Image.Image:
    """Render a circular user avatar from an image file or fallback monogram."""
    ar, ag, ab = parse_hex_rgb(accent_hex)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    mask = Image.new("L", (size, size), 0)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.ellipse((2, 2, size - 2, size - 2), fill=255)

    loaded: Image.Image | None = None
    if avatar_path:
        path_obj = Path(avatar_path)
        if path_obj.is_file():
            try:
                raw = Image.open(path_obj).convert("RGBA")
                loaded = ImageOps.fit(raw, (size, size), method=Image.Resampling.LANCZOS)
            except Exception:
                loaded = None

    if loaded is not None:
        canvas.paste(loaded, (0, 0), mask)
    else:
        draw = ImageDraw.Draw(canvas)
        draw.ellipse((2, 2, size - 2, size - 2), fill=(30, 41, 59, 255))
        initial = (display_name.strip()[:1] or "H").upper()
        font = ImageFont.load_default()
        bbox = draw.textbbox((0, 0), initial, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        draw.text(((size - tw) / 2, (size - th) / 2 - 1), initial, fill=(248, 250, 252, 255), font=font)

    ring_draw = ImageDraw.Draw(canvas)
    ring_draw.ellipse((1, 1, size - 2, size - 2), outline=(ar, ag, ab, 255), width=2)
    return canvas
