"""Programmatic Hey Chatbot logo renderer for desktop UI and Siri/Gravity orb."""

from __future__ import annotations

from PIL import Image, ImageDraw


def render_logo_image(size: int = 96) -> Image.Image:
    """Render the Hey Chatbot squircle + soundwave orb logo in memory."""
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
        fill=(16, 185, 129, 45),
        outline=(56, 189, 248, 220),
        width=max(2, size // 36),
    )

    # 5 soundwave bars matching assets/branding/hey_chatbot_logo.svg
    bar_specs = [
        (0.32, 0.20, (16, 185, 129, 255)),
        (0.41, 0.34, (16, 185, 129, 255)),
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
