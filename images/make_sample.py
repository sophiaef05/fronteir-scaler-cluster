"""Create an illustrative USI club-event poster, not a real event notice."""
from pathlib import Path
from PIL import Image, ImageDraw

poster = Image.new("RGB", (500, 400), (18, 55, 80))
draw = ImageDraw.Draw(poster)
draw.rectangle((25, 25, 475, 110), fill=(0, 138, 152))
draw.text((45, 55), "USI CLUB FAIR", fill="white", font_size=34)
draw.text((45, 155), "Campus event poster", fill="white", font_size=28)
draw.text((45, 215), "Illustrative classroom example", fill="white", font_size=23)
draw.text((45, 315), "500 x 400 pixels", fill=(255, 210, 140), font_size=25)
path = Path(__file__).resolve().parent / "sample.png"
poster.save(path)
print(path)
