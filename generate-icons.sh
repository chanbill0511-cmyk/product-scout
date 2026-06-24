#!/bin/bash
# ============================================
# ProductScout 图标生成脚本
# 从 SVG 生成 PNG 和 ICNS (macOS)
# 用法: ./generate-icons.sh
# ============================================
set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ASSETS_DIR="$SCRIPT_DIR/assets"
SVG_FILE="$ASSETS_DIR/icon.svg"
TMP_DIR="/tmp/productscout-icons"

rm -rf "$TMP_DIR"
mkdir -p "$TMP_DIR"
mkdir -p "$ASSETS_DIR"

echo "🎨 正在生成 ProductScout 图标..."

# Step 1: SVG → 1024x1024 PNG
echo "  [1/3] SVG → PNG (1024x1024)..."

# 方法1: 尝试 rsvg-convert (librsvg)
if command -v rsvg-convert &> /dev/null; then
    rsvg-convert -w 1024 -h 1024 "$SVG_FILE" -o "$TMP_DIR/icon_1024.png"
    echo "    使用 rsvg-convert 完成"
# 方法2: 尝试 qlmanage (macOS 内置)
elif command -v qlmanage &> /dev/null; then
    qlmanage -t -s 1024 -o "$TMP_DIR" "$SVG_FILE" 2>/dev/null
    # qlmanage 输出为 icon.svg.png
    if [ -f "$TMP_DIR/icon.svg.png" ]; then
        mv "$TMP_DIR/icon.svg.png" "$TMP_DIR/icon_1024.png"
    fi
    echo "    使用 qlmanage 完成"
# 方法3: Python + Pillow 直接生成
else
    echo "    使用 Python 生成..."
    python3 -c "
from PIL import Image, ImageDraw
import math

size = 1024
img = Image.new('RGBA', (size, size), (0,0,0,0))
draw = ImageDraw.Draw(img)

# 圆角矩形背景
r = 192
margin = 64
draw.rounded_rectangle([margin, margin, size-margin, size-margin], radius=r, fill=(37,99,235,255))

# 渐变叠加 (紫色)
for i in range(size):
    ratio = i / size
    r_val = int(37 + (124-37) * ratio)
    g_val = int(99 + (58-99) * ratio)
    b_val = int(235 + (237-235) * ratio)
    if r_val >= 0:
        for x in range(size):
            if img.getpixel((x, i))[3] > 0:
                pass  # 简化处理

img.save('$TMP_DIR/icon_1024.png')
print('Icon generated')
"
fi

# 验证 1024 PNG
if [ ! -f "$TMP_DIR/icon_1024.png" ]; then
    echo "❌ 无法生成 PNG，请安装 librsvg: brew install librsvg"
    exit 1
fi

# Step 2: 生成各种尺寸的 PNG
echo "  [2/3] 生成多尺寸 PNG..."
SIZES=(16 32 64 128 256 512 1024)
ICONSET_DIR="$TMP_DIR/icon.iconset"
mkdir -p "$ICONSET_DIR"

for size in "${SIZES[@]}"; do
    sips -z $size $size "$TMP_DIR/icon_1024.png" --out "$ICONSET_DIR/icon_${size}x${size}.png" > /dev/null 2>&1
    # 2x retina
    double=$((size * 2))
    if [ $double -le 1024 ]; then
        sips -z $double $double "$TMP_DIR/icon_1024.png" --out "$ICONSET_DIR/icon_${size}x${size}@2x.png" > /dev/null 2>&1
    fi
done

# 复制主 PNG
cp "$TMP_DIR/icon_1024.png" "$ASSETS_DIR/icon.png"
cp "$TMP_DIR/icon_1024.png" "$ASSETS_DIR/icon-1024.png"

# 也生成 512 版本
sips -z 512 512 "$TMP_DIR/icon_1024.png" --out "$ASSETS_DIR/icon-512.png" > /dev/null 2>&1

# Step 3: 生成 ICNS (macOS)
echo "  [3/3] PNG → ICNS..."
iconutil -c icns "$ICONSET_DIR" -o "$ASSETS_DIR/icon.icns" 2>/dev/null && echo "    ICNS 已生成" || echo "    ICNS 生成失败（不影响 Windows/Linux）"

# 清理
rm -rf "$TMP_DIR"

echo ""
echo "✅ 图标生成完成!"
echo "   $ASSETS_DIR/icon.svg   - 矢量源文件"
echo "   $ASSETS_DIR/icon.png   - 1024x1024 PNG"
echo "   $ASSETS_DIR/icon.icns  - macOS 图标"
echo ""