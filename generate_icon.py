#!/usr/bin/env python3
"""ProductScout 图标生成器 — 蓝色靶心图标（与登录页 Logo 一致）"""
import os
from PIL import Image, ImageDraw

SIZE = 1024
MARGIN = 64
RADIUS = 192

img = Image.new('RGBA', (SIZE, SIZE), (0, 0, 0, 0))
draw = ImageDraw.Draw(img)

# 蓝紫渐变背景
for y in range(MARGIN, SIZE - MARGIN):
    ratio = (y - MARGIN) / (SIZE - 2 * MARGIN)
    r = int(37 + (124 - 37) * ratio)
    g = int(99 + (58 - 99) * ratio)
    b = int(235 + (237 - 235) * ratio)
    for x in range(MARGIN, SIZE - MARGIN):
        # 检查是否在圆角矩形内
        dx = max(abs(x - SIZE // 2) - (SIZE // 2 - MARGIN - RADIUS), 0)
        dy = max(abs(y - SIZE // 2) - (SIZE // 2 - MARGIN - RADIUS), 0)
        if dx * dx + dy * dy <= RADIUS * RADIUS:
            draw.point((x, y), fill=(r, g, b, 255))

# 靶心图标
draw = ImageDraw.Draw(img)
cx, cy = SIZE // 2, int(SIZE * 0.47)

# 外圈
r = int(SIZE * 0.175)
draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(255, 255, 255, 242), width=20)

# 上方箭头
arrow_top = int(SIZE * 0.195)
arrow_bottom = int(SIZE * 0.39)
arrow_half = int(SIZE * 0.05)
draw.polygon([
    (cx, arrow_top),
    (cx + arrow_half * 2, arrow_bottom),
    (cx - arrow_half, int(cy - SIZE * 0.14)),
    (cx - arrow_half * 2, arrow_bottom)
], fill=(255, 255, 255, 230))

# 中心圆点
dot_r = int(SIZE * 0.044)
draw.ellipse([cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r], fill=(255, 255, 255, 255))

# 下方竖线
draw.line([(cx, cy + dot_r + 4), (cx, int(SIZE * 0.68))], fill=(255, 255, 255, 255), width=20)

# 底部横线
bar_y = int(SIZE * 0.645)
bar_w = int(SIZE * 0.09)
draw.line([(cx - bar_w, bar_y), (cx + bar_w, bar_y)], fill=(255, 255, 255, 180), width=16)

# 保存
assets_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'assets')
os.makedirs(assets_dir, exist_ok=True)

img.save(os.path.join(assets_dir, 'icon-1024.png'), 'PNG')
print("icon-1024.png generated")

img512 = img.resize((512, 512), Image.LANCZOS)
img512.save(os.path.join(assets_dir, 'icon-512.png'), 'PNG')
print("icon-512.png generated")

img256 = img.resize((256, 256), Image.LANCZOS)
img256.save(os.path.join(assets_dir, 'icon.png'), 'PNG')
print("icon.png generated")

# ICNS
sizes = [(16, '16x16'), (32, '16x16@2x'), (32, '32x32'), (64, '32x32@2x'),
         (128, '128x128'), (256, '128x128@2x'), (256, '256x256'), (512, '256x256@2x'),
         (512, '512x512'), (1024, '512x512@2x')]
iconset = os.path.join(assets_dir, 'icon.iconset')
os.makedirs(iconset, exist_ok=True)
for size, name in sizes:
    img.resize((size, size), Image.LANCZOS).save(os.path.join(iconset, f'icon_{name}.png'), 'PNG')

os.system(f'iconutil -c icns "{iconset}" -o "{os.path.join(assets_dir, "icon.icns")}"')
import shutil
shutil.rmtree(iconset, ignore_errors=True)
print("icon.icns generated")
print("All icons generated successfully!")