"""生成 loltext.ico 图标"""
from PIL import Image, ImageDraw, ImageFont
import os

SIZE = 256
OUT = os.path.join(os.path.dirname(__file__), "loltext.ico")

img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
draw = ImageDraw.Draw(img)

# 圆角背景 - 深色底
margin = 16
r = 48
draw.rounded_rectangle(
    [margin, margin, SIZE - margin, SIZE - margin],
    radius=r,
    fill=(22, 22, 30, 255),
)

# A high-contrast L and three ascending stat bars stay legible in the tray.
draw.line([(65, 57), (65, 194), (195, 194)], fill="#edcc90", width=25, joint="curve")
for index, top in enumerate((126, 93, 60)):
    x = 98 + index * 36
    draw.rounded_rectangle((x, top, x+22, 161), radius=6, fill="#60e2cd")
# 保存多尺寸 .ico
img.save(OUT, format="ICO", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
print(f"✓ 图标已生成: {OUT}")