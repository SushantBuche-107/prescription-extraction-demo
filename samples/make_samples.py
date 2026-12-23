from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


CASES = {
    "digital_clean": ("Clean digital prescription", "digital", "Aster Vale", "2025-01-17"),
    "scan_retry": ("Scan with a JSON retry", "scanned", "Briar Vale", "17 January 2025"),
    "photo_ambiguous": ("Photo with an ambiguous date", "photo", "Cedar Vale", "03/04/26"),
    "handwritten_missing": ("Handwritten with a missing dose", "handwritten", "Dune Vale", "2025-01-17"),
    "digital_schema_fail": ("Digital with three schema failures", "digital", "Elm Vale", "2025-01-17"),
}


def sample_bytes(case_id: str) -> tuple[str, bytes]:
    _, source_type, patient, date = CASES[case_id]
    lines = [
        "SYNTHETIC PRESCRIPTION",
        f"Patient: {patient}",
        "Prescriber: Dr. Rowan Finch",
        f"Date: {date}",
        "Medicine: Velora",
        "Strength: 7 mg",
        "Dose:" if source_type == "handwritten" else "Dose: 1 tablet",
        "Frequency: nightly",
        "Duration: 6 days",
    ]
    if source_type == "digital":
        return f"{case_id}.txt", "\n".join(lines).encode("utf-8")

    background = {"scanned": "#f2f2f2", "photo": "#fff1d8", "handwritten": "#fffbea"}[source_type]
    image = Image.new("RGB", (680, 470), background)
    font = ImageFont.load_default(size=25)
    draw = ImageDraw.Draw(image)
    for index, line in enumerate(lines):
        x, y = 42, 38 + index * 43
        if source_type == "handwritten":
            strip = Image.new("RGBA", (570, 38))
            ImageDraw.Draw(strip).text((4, 0), line, fill="#1c3272", font=font)
            strip = strip.rotate((index % 3) - 1, resample=Image.Resampling.BICUBIC)
            image.paste(strip, (x + index % 4 * 4, y), strip)
        else:
            draw.text((x, y), line, fill="#272727", font=font)
    if source_type == "photo":
        image = image.rotate(-4, fillcolor="#5d5143", resample=Image.Resampling.BICUBIC)
    buffer = BytesIO()
    image_format = "JPEG" if source_type == "photo" else "PNG"
    image.save(buffer, format=image_format)
    return f"{case_id}{'.jpg' if image_format == 'JPEG' else '.png'}", buffer.getvalue()


if __name__ == "__main__":
    for case_id in CASES:
        name, data = sample_bytes(case_id)
        path = Path(__file__).with_name(name)
        path.write_bytes(data)
        print(path.name)
