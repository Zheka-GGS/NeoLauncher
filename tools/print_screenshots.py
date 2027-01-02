"""Print CI screenshots into the job log as base64, so they can be reviewed."""
import base64
import io
import sys
from pathlib import Path

from PIL import Image

for path in sorted(Path(sys.argv[1]).glob("*.png")):
    image = Image.open(path).convert("RGB")
    image.thumbnail((1000, 1000))
    buffer = io.BytesIO()
    image.quantize(64).save(buffer, "PNG", optimize=True)
    print(f"SHOT-BEGIN {path.stem}")
    text = base64.b64encode(buffer.getvalue()).decode()
    for start in range(0, len(text), 4000):
        print("SHOT " + text[start:start + 4000])
    print("SHOT-END")
