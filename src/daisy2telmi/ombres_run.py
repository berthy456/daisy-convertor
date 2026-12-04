"""Draw Lunii covers out of book pictures, with the shadow-and-light models.

    python -I ombres_run.py job.json

`ombres.make_covers` writes the job - a list of `[source, dest]` pairs, the model
folder, the card's canvas and the fine-tuning values - and runs this with the Python
it built for the cover tools, which is the only interpreter on the machine holding
rembg, OpenCV and onnxruntime. This file is therefore not imported by the package and
carries no import of it: the app's own binaries ship none of those modules, so the
models are loaded by a Python outside the app, handed the whole job as one JSON file.

The steps, in the order the workflow runs them:

1. cut the cover down to its main subject, and drop the small parts around it
2. blur the subject slightly
3. paint the subject with the style model, blended back over the original
4. rebuild it out of three tones on a black ground, with a light outline, the
   clothes kept white, the midtones grey, the shadows and the shine dark
5. fit the result on the card's own canvas

The input is always the picture the user cropped: the crop and the zoom happen in
the window first, and their result is this pipeline's source.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image, ImageFilter
from rembg import new_session, remove

# The model that cuts the subject out is named by rembg, which looks it up in
# U2NET_HOME — the app's own model folder — so nothing here downloads a model.
CUT_MODEL = "isnet-general-use"
PAINT_MODEL = "face_paint_512_v2_0.onnx"

# The room the scene keeps to itself inside the card, the bands the midtones are
# read against, the outline's own tone, the smallest shine patch kept, and how the
# local contrast is tiled. These are the card's own numbers, not a taste.
SCENE_MAX = (290, 210)
MID_MIN = 55
MID_MAX = 200
OUTLINE_VALUE = 255
SHINE_MIN_AREA = 30
CONTRAST_TILE = 8
TONES = (2, 98)  # the ends of the subject's own range, as percentiles


def isolate_subject(path: str, session, keep_ratio: float) -> Image.Image:
    """The cover with only its main subject left, as an RGBA picture."""
    rgba = remove(Image.open(path).convert("RGB"), session=session, alpha_matting=False)
    alpha = np.array(rgba.split()[-1])
    count, labels, stats, _ = cv2.connectedComponentsWithStats(alpha, connectivity=8)
    if count > 1:
        areas = stats[1:, cv2.CC_STAT_AREA]
        biggest = areas.max()
        kept = [index + 1 for index, area in enumerate(areas) if area >= biggest * keep_ratio]
        rgba.putalpha(Image.fromarray(np.isin(labels, kept).astype(np.uint8) * 255))
    return rgba


def blur(rgba: Image.Image, radius: float) -> Image.Image:
    if radius <= 0:
        return rgba
    softened = rgba.convert("RGB").filter(ImageFilter.GaussianBlur(radius=radius))
    softened.putalpha(rgba.split()[-1])
    return softened


def paint(rgba: Image.Image, session, blend: float) -> Image.Image:
    """The subject repainted by the style model, blended back over what it was."""
    box = rgba.getbbox()
    if box is None:
        return rgba
    crop = rgba.crop(box)
    original = crop.convert("RGB")
    size = original.size
    batch = np.transpose(np.array(original.resize((512, 512), Image.LANCZOS)).astype(np.float32) / 255.0, (2, 0, 1))[
        None, ...
    ]
    answer = session.run(None, {session.get_inputs()[0].name: batch})[0]
    painted = np.clip(np.squeeze(answer, 0).transpose(1, 2, 0) * 255.0, 0, 255).astype(np.uint8)
    painted = Image.fromarray(painted).resize(size, Image.LANCZOS)
    if blend < 1.0:
        painted = Image.blend(original, painted, blend)
    painted = painted.convert("RGBA")
    painted.putalpha(crop.split()[-1])
    out = Image.new("RGBA", rgba.size, (0, 0, 0, 0))
    out.paste(painted, box[:2])
    return out


def rebuild(styled: Image.Image, source: Image.Image, values: dict) -> Image.Image:
    """The subject rebuilt out of three tones and a light outline on a black ground.

    `styled` is what the models made; `source` is the same subject before the
    painting, which is where the shine is read from — the painted version has
    flattened it away.

    The work is done `supersample` times bigger than the card, because the outline
    and the shine patches are a few pixels wide at 320x240 and would vanish.
    """
    scale = max(1, int(values["supersample"]))
    original = styled.size
    if scale > 1:
        big = (original[0] * scale, original[1] * scale)
        styled = styled.resize(big, Image.LANCZOS)
        source = source.resize(big, Image.LANCZOS)
    width, height = styled.size

    alpha = np.array(styled.split()[-1])
    subject = alpha > 128
    if not subject.any():
        return Image.new("RGB", original, (0, 0, 0))

    gray = np.array(styled.convert("L")).astype(np.float32)
    low, high = np.percentile(gray[subject], TONES)
    if high - low > 5:
        gray = np.clip((gray - low) / (high - low) * 255.0, 0, 255)
    gray = cv2.createCLAHE(
        clipLimit=float(values["contrast_boost"]), tileGridSize=(CONTRAST_TILE, CONTRAST_TILE)
    ).apply(gray.astype(np.uint8))

    # Below this line down the subject the tones are read as clothes, and stay
    # white; above it the same tones are the skin and the background.
    box = styled.getbbox()
    clothes = np.ones((height, width), dtype=bool)
    if box:
        clothes = np.zeros((height, width), dtype=bool)
        cutoff = box[1] + int((box[3] - box[1]) * values["clothes_at"])
        clothes[cutoff:, :] = True

    tones = np.full((height, width, 3), int(values["white_value"]), np.uint8)
    mid = (gray > MID_MIN) & (gray < MID_MAX) & clothes & subject
    tones[mid] = (int(values["gray_value"]),) * 3
    tones[(gray < int(values["dark_below"])) & subject] = (int(values["dark_value"]),) * 3

    # The shine is read off the unpainted subject: the style model flattens the
    # highlights it is meant to keep.
    source_gray = np.array(source.convert("RGB").convert("L")).astype(np.float32)
    shine = (source_gray >= np.percentile(source_gray[subject], values["shine_at"])) & subject
    shine = cv2.morphologyEx(shine.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(shine, connectivity=8)
    for index in range(1, count):
        if stats[index, cv2.CC_STAT_AREA] >= SHINE_MIN_AREA * scale * scale:
            tones[labels == index] = (int(values["dark_value"]),) * 3

    edge = int(values["outline"]) * scale * 2 + 1
    dilated = cv2.dilate(subject.astype(np.uint8), np.ones((edge, edge), np.uint8))

    cover = Image.new("RGB", (width, height), (0, 0, 0))
    cover.paste(Image.fromarray(np.full((height, width, 3), OUTLINE_VALUE, np.uint8)), mask=Image.fromarray((dilated & ~subject).astype(np.uint8) * 255))
    cover.paste(Image.fromarray(tones), mask=Image.fromarray(alpha))
    if scale > 1:
        cover = cover.resize(original, Image.LANCZOS)
    return cover


def fit(image: Image.Image, canvas: tuple[int, int]) -> Image.Image:
    """The scene centred on the card's canvas, never enlarged past it."""
    width, height = image.size
    scale = min(SCENE_MAX[0] / width, SCENE_MAX[1] / height, 1.0)
    size = (max(1, int(round(width * scale))), max(1, int(round(height * scale))))
    cover = Image.new("RGB", canvas, (0, 0, 0))
    cover.paste(image.resize(size, Image.LANCZOS), ((canvas[0] - size[0]) // 2, (canvas[1] - size[1]) // 2))
    return cover


def draw(source: str, dest: str, cut, style, values: dict, canvas: tuple[int, int]) -> None:
    subject = isolate_subject(source, cut, values["keep_ratio"])
    styled = blur(subject, values["blur"])
    if values["paint"]:
        styled = paint(styled, style, values["paint_blend"])
    fit(rebuild(styled, subject, values), canvas).save(dest)


def main(argv: list[str]) -> int:
    job = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    values = job["params"]
    canvas = tuple(job["canvas"])
    # Each model is loaded once for the whole list: a story's scenes are hundreds of
    # pictures, and loading 180 MB per picture would spend the run on the loading.
    cut = new_session(CUT_MODEL)
    style = (
        ort.InferenceSession(str(Path(job["models"]) / PAINT_MODEL), providers=["CPUExecutionProvider"])
        if values["paint"]
        else None
    )
    total = len(job["covers"])
    for index, (source, dest) in enumerate(job["covers"], start=1):
        print(f"redrawing {index}/{total}: {Path(source).name}")
        draw(source, dest, cut, style, values, canvas)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
