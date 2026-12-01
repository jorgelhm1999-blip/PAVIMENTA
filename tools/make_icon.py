from pathlib import Path
from PIL import Image, ImageDraw

path = Path("build")
path.mkdir(exist_ok=True)
image = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
draw = ImageDraw.Draw(image)
draw.rounded_rectangle((0, 0, 255, 255), radius=54, fill="#17283c")
draw.rounded_rectangle((55, 45, 99, 214), radius=9, fill="#69d6af")
draw.rounded_rectangle((75, 45, 200, 145), radius=25, fill="#69d6af")
draw.rounded_rectangle((108, 76, 166, 115), radius=10, fill="#17283c")
draw.line((124, 175, 202, 175), fill="#e6bb7c", width=10)
draw.line((124, 207, 202, 207), fill="#e6bb7c", width=10)
image.save(path / "pavimenta.ico", sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])
