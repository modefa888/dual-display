#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 Windows 版图标：icon.svg + icon.ico（与 Linux 版视觉一致）。

需要 python3-cairo：pip install pycairo
生成后 icon.ico 可直接被 tkinter / PyInstaller / 快捷方式使用。
"""

import io
import os
import struct

import cairo

HERE = os.path.dirname(os.path.abspath(__file__))
SVG_FILE = os.path.join(HERE, "icon.svg")
ICO_FILE = os.path.join(HERE, "icon.ico")
SIZES = (16, 24, 32, 48, 64, 128, 256)

SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">
  <rect x="1" y="1" width="62" height="62" rx="15" fill="#0081ff"/>
  <rect x="11.5" y="15.5" width="41" height="26" rx="4" fill="none" stroke="#ffffff" stroke-width="3.4"/>
  <rect x="28" y="44.5" width="8" height="3.6" fill="#ffffff"/>
  <rect x="19" y="48.5" width="26" height="3.4" rx="1.7" fill="#ffffff"/>
  <path d="M34.6 21.2a7.6 7.6 0 1 0 7.6 7.6 6.1 6.1 0 1 1-7.6-7.6z" fill="#ffffff"/>
</svg>
"""


def surface(size):
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    ctx = cairo.Context(surf)
    ctx.scale(size / 64.0, size / 64.0)

    def rounded(x, y, w, h, r):
        ctx.new_sub_path()
        ctx.arc(x + w - r, y + r, r, -3.141592653589793 / 2, 0)
        ctx.arc(x + w - r, y + h - r, r, 0, 3.141592653589793 / 2)
        ctx.arc(x + r, y + h - r, r, 3.141592653589793 / 2, 3.141592653589793)
        ctx.arc(x + r, y + r, r, 3.141592653589793, 1.5 * 3.141592653589793)
        ctx.close_path()

    ctx.set_source_rgb(0.0, 0.505, 1.0)
    rounded(1, 1, 62, 62, 15)
    ctx.fill()

    ctx.set_line_width(3.4)
    ctx.set_source_rgb(1, 1, 1)
    rounded(11.5, 15.5, 41, 26, 4)
    ctx.stroke()
    ctx.rectangle(28, 44.5, 8, 3.6)
    ctx.fill()
    rounded(19, 48.5, 26, 3.4, 1.7)
    ctx.fill()

    ctx.arc(34.0, 28.9, 7.4, 0, 2 * 3.141592653589793)
    ctx.fill()
    ctx.set_operator(cairo.OPERATOR_CLEAR)
    ctx.arc(36.9, 25.9, 6.0, 0, 2 * 3.141592653589793)
    ctx.fill()
    ctx.set_operator(cairo.OPERATOR_OVER)
    surf.flush()
    return surf


def main():
    with open(SVG_FILE, "w", encoding="utf-8") as fh:
        fh.write(SVG)

    images = []
    for size in SIZES:
        buf = io.BytesIO()
        surface(size).write_to_png(buf)
        images.append((size, buf.getvalue()))

    offset = 6 + 16 * len(images)
    header = struct.pack("<HHH", 0, 1, len(images))
    for size, data in images:
        header += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0,
                              1, 32, len(data), offset)
        offset += len(data)
    with open(ICO_FILE, "wb") as fh:
        fh.write(header + b"".join(data for _size, data in images))

    print("已生成 %s 和 %s" % (SVG_FILE, ICO_FILE))


if __name__ == "__main__":
    main()
