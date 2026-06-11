"""把蒜从照片里抠出来，生成透明底 PNG 素材。"""
import sys
from pathlib import Path

from PIL import Image, ImageOps
from rembg import remove, new_session

SRC_DIR = Path("/Users/ehab/Desktop/日月光华/蒜的照片")
OUT_DIR = Path(__file__).resolve().parent.parent / "assets"
OUT_DIR.mkdir(exist_ok=True)


def cutout(name: str, out_name: str, model: str = "isnet-general-use") -> None:
    img = Image.open(SRC_DIR / name)
    img = ImageOps.exif_transpose(img)
    session = new_session(model)
    result = remove(
        img,
        session=session,
        alpha_matting=True,
        alpha_matting_foreground_threshold=240,
        alpha_matting_background_threshold=15,
        alpha_matting_erode_size=8,
    )
    bbox = result.getbbox()
    if bbox:
        result = result.crop(bbox)
    result.save(OUT_DIR / out_name)
    print(f"{out_name}: {result.size}")


if __name__ == "__main__":
    name, out_name = sys.argv[1], sys.argv[2]
    model = sys.argv[3] if len(sys.argv) > 3 else "isnet-general-use"
    cutout(name, out_name, model)
