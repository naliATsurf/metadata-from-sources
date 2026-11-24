"""Writing a small PDF for a test, so that no real document is needed.

Only what the PDF tests need: pages of text lines, each placed on the page, in the
regular or the bold of a standard font, and drawn in the order given, which is the
order a PDF is read in. A page with no lines stands for a scanned page: it has no text.
"""

from pathlib import Path
from typing import List, NamedTuple, Sequence

WIDTH, HEIGHT = 612, 792


class Line(NamedTuple):
    """One line of text, ``top`` points down from the top of the page."""

    x: float
    top: float
    text: str
    size: float = 10.0
    bold: bool = False


def _escaped(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_pdf(path: Path, pages: Sequence[Sequence[Line]]) -> Path:
    """Write ``pages`` as a PDF at ``path``."""
    objects: List[bytes] = [b"", b""]               # the catalog and the page tree, last
    font = "<< /Type /Font /Subtype /Type1 /BaseFont /{} /Encoding /WinAnsiEncoding >>"
    objects += [font.format("Helvetica").encode(), font.format("Helvetica-Bold").encode()]
    kids = []
    for lines in pages:
        stream = "\n".join(
            f"BT /{'F2' if line.bold else 'F1'} {line.size} Tf "
            f"{line.x} {HEIGHT - line.top - line.size} Td ({_escaped(line.text)}) Tj ET"
            for line in lines
        ).encode("latin-1")
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        objects.append((
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {WIDTH} {HEIGHT}] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {len(objects)} 0 R >>"
        ).encode())
        kids.append(len(objects))
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = (
        f"<< /Type /Pages /Kids [{' '.join(f'{kid} 0 R' for kid in kids)}] "
        f"/Count {len(kids)} >>"
    ).encode()

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1, xref,
    )
    path.write_bytes(bytes(out))
    return path
