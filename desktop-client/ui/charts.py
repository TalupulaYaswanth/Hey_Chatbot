"""Lightweight pure-Tkinter Canvas chart widgets (Bar & Donut charts)."""

from __future__ import annotations

import tkinter as tk


def draw_bar_chart(
    canvas: tk.Canvas,
    data: dict[str, int],
    accent_hex: str = "#10B981",
    title: str = "",
) -> None:
    """Render a crisp dark-mode bar chart on a tkinter.Canvas."""
    canvas.delete("all")
    width = max(320, int(canvas.cget("width")))
    height = max(180, int(canvas.cget("height")))

    if title:
        canvas.create_text(
            14,
            14,
            text=title,
            anchor="nw",
            fill="#F8FAFC",
            font=("Segoe UI", 10, "bold"),
        )

    if not data:
        canvas.create_text(width / 2, height / 2, text="No data yet", fill="#94A3B8", font=("Segoe UI", 9))
        return

    items = list(data.items())
    max_val = max([v for _, v in items] + [1])
    pad_left, pad_right, pad_top, pad_bottom = 24, 20, 42, 34
    plot_w = width - pad_left - pad_right
    plot_h = height - pad_top - pad_bottom
    slot_w = plot_w / max(1, len(items))
    bar_w = max(16, min(42, slot_w * 0.56))

    # Subtle baseline
    base_y = height - pad_bottom
    canvas.create_line(pad_left, base_y, width - pad_right, base_y, fill="#263449", width=1)

    for idx, (label, val) in enumerate(items):
        cx = pad_left + slot_w * (idx + 0.5)
        bar_h = (val / max_val) * (plot_h - 10)
        x0 = cx - bar_w / 2
        x1 = cx + bar_w / 2
        y0 = base_y - bar_h
        y1 = base_y

        fill_color = accent_hex if val > 0 else "#1E293B"
        canvas.create_rectangle(x0, y0, x1, y1, fill=fill_color, outline="")
        canvas.create_text(
            cx,
            y0 - 8,
            text=str(val),
            fill="#F8FAFC",
            font=("Segoe UI", 8, "bold"),
        )
        short_lbl = label[-5:] if len(label) == 10 and label[4] == "-" else label[:8]
        canvas.create_text(
            cx,
            base_y + 12,
            text=short_lbl,
            fill="#94A3B8",
            font=("Segoe UI", 8),
        )


def draw_donut_chart(
    canvas: tk.Canvas,
    data: dict[str, int],
    accent_hex: str = "#10B981",
    title: str = "",
) -> None:
    """Render a category breakdown donut chart + legend on a tkinter.Canvas."""
    canvas.delete("all")
    width = max(320, int(canvas.cget("width")))
    height = max(180, int(canvas.cget("height")))

    if title:
        canvas.create_text(
            14,
            14,
            text=title,
            anchor="nw",
            fill="#F8FAFC",
            font=("Segoe UI", 10, "bold"),
        )

    palette = [accent_hex, "#38BDF8", "#A855F7", "#F59E0B", "#F43F5E"]
    total = sum(max(0, v) for v in data.values())
    cx, cy, r = 95, height // 2 + 10, 56

    if total == 0:
        canvas.create_oval(cx - r, cy - r, cx + r, cy + r, outline="#263449", width=16)
        canvas.create_text(cx, cy, text="0", fill="#94A3B8", font=("Segoe UI", 12, "bold"))
        return

    start_angle = 90.0
    for idx, (label, val) in enumerate(data.items()):
        color = palette[idx % len(palette)]
        if val > 0:
            extent = -(val / total) * 360.0
            if abs(extent) >= 359.9:
                canvas.create_oval(cx - r, cy - r, cx + r, cy + r, outline=color, width=16)
            else:
                canvas.create_arc(
                    cx - r,
                    cy - r,
                    cx + r,
                    cy + r,
                    start=start_angle,
                    extent=extent,
                    style="arc",
                    outline=color,
                    width=16,
                )
            start_angle += extent

        ly = 48 + idx * 24
        canvas.create_rectangle(185, ly, 197, ly + 12, fill=color, outline="")
        canvas.create_text(
            204,
            ly + 6,
            text=f"{label[:14]}: {val}",
            anchor="w",
            fill="#F8FAFC",
            font=("Segoe UI", 8),
        )

    canvas.create_text(cx, cy, text=str(total), fill="#F8FAFC", font=("Segoe UI", 13, "bold"))
