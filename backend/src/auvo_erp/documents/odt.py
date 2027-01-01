"""ODT-Vorlagen mit Platzhaltern wie in Dolibarr füllen.

- `{name}` wird durch den Wert ersetzt (XML-maskiert, Zeilenumbruch → `<text:line-break/>`),
  in `content.xml` und `styles.xml` (Kopf- und Fußzeilen). Unbekannte Platzhalter bleiben leer.
- `[!-- BEGIN row.lines --]` … `[!-- END row.lines --]` wiederholt je Zeile aus `rows["lines"]`:
  die ganze Tabellenzeile, wenn beide Marken in derselben Zeile stehen, sonst den Abschnitt
  dazwischen. Platzhalter der Zeile (`{line_qty}` …) kommen aus dem Zeilen-Dict.
- Bilder mit Namen (in LibreOffice: Format → Name), z. B. `logo` oder `girocode`, werden durch
  das übergebene Bild ersetzt (Breite bleibt, Höhe nach Seitenverhältnis); ohne Bild entfällt
  der Rahmen.

LibreOffice zerteilt Platzhalter manchmal durch Formatierungen
(`{company_<text:span>name</text:span>}`); solche Stellen werden vor dem Ersetzen
zusammengefügt.
"""

import io
import re
import struct
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from xml.sax.saxutils import escape

MIMETYPE = "application/vnd.oasis.opendocument.text"
_PARTS = ("content.xml", "styles.xml")

_NAME = r"[A-Za-z0-9_]+"
_PLACEHOLDER = re.compile(r"\{(" + _NAME + r")\}")
# Platzhalter oder Schleifenmarke, durch Tags zerteilt: Inhalt ohne Tags prüfen
_SPLIT = re.compile(r"\{(?:[A-Za-z0-9_]|<[^>]*>)+\}|\[(?:[^\[\]<]|<[^>]*>)*?--\]")
_TAG = re.compile(r"<[^>]*>")
_BLOCK = re.compile(
    r"\[!-- BEGIN (row|segment)\.(" + _NAME + r") --\](.*?)\[!-- END \1\.\2 --\]", re.S
)
_FRAME = re.compile(r"<draw:frame\b[^>]*>.*?</draw:frame>", re.S)


class TemplateError(ValueError):
    """Vorlage ist keine gültige ODT-Textdatei (Meldung auf Deutsch)."""


@dataclass(frozen=True)
class Image:
    data: bytes
    # "image/png" oder "image/jpeg"
    media_type: str


@dataclass
class TemplateInfo:
    placeholders: set[str] = field(default_factory=set)
    # Schleifen, z. B. {"lines": {"line_qty", …}}
    blocks: dict[str, set[str]] = field(default_factory=dict)
    images: set[str] = field(default_factory=set)


def _open(data: bytes) -> zipfile.ZipFile:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        mimetype = zf.read("mimetype").decode("ascii", "replace").strip()
        if mimetype != MIMETYPE:
            raise TemplateError("Keine ODT-Textdatei (LibreOffice Writer, .odt)")
        for part in _PARTS:
            zf.getinfo(part)
    except (zipfile.BadZipFile, KeyError, UnicodeDecodeError) as exc:
        raise TemplateError("Keine gültige ODT-Datei") from exc
    return zf


def _join_split(xml: str) -> str:
    """Durch Formatierungen zerteilte Platzhalter und Marken zusammenfügen."""

    def fix(m: re.Match) -> str:
        raw = m.group(0)
        if "<" not in raw:
            return raw
        plain = _TAG.sub("", raw)
        if _PLACEHOLDER.fullmatch(plain) or re.fullmatch(
            r"\[!-- (BEGIN|END) (row|segment)\." + _NAME + r" --\]", plain
        ):
            # Text zusammen vor die Tags stellen: die Reihenfolge der Tags bleibt, das XML
            # also gültig (leere Formatierungen bleiben stehen)
            return plain + "".join(_TAG.findall(raw))
        return raw

    return _SPLIT.sub(fix, xml)


def _value(value: object) -> str:
    text = "" if value is None else str(value)
    out = []
    for i, line in enumerate(text.replace("\r\n", "\n").split("\n")):
        if i:
            out.append("<text:line-break/>")
        out.append("<text:tab/>".join(escape(part) for part in line.split("\t")))
    return "".join(out)


def _fill(xml: str, values: Mapping[str, object], *, clear_unknown: bool) -> str:
    def repl(m: re.Match) -> str:
        name = m.group(1)
        if name in values:
            return _value(values[name])
        return "" if clear_unknown else m.group(0)

    return _PLACEHOLDER.sub(repl, xml)


def _row_bounds(xml: str, start: int, end: int) -> tuple[int, int] | None:
    """Tabellenzeile, die start und end umschließt (sonst None)."""
    row_start = xml.rfind("<table:table-row", 0, start)
    if row_start < 0 or xml.rfind("</table:table-row>", row_start, start) >= 0:
        return None
    row_end = xml.find("</table:table-row>", end)
    if row_end < 0 or xml.rfind("<table:table-row", start, end) >= 0:
        return None
    if xml.find("<table:table-row", end, row_end) >= 0:
        return None
    return row_start, row_end + len("</table:table-row>")


def _expand_blocks(xml: str, rows: Mapping[str, Sequence[Mapping[str, object]]]) -> str:
    while m := _BLOCK.search(xml):
        name = m.group(2)
        items = rows.get(name, ())
        bounds = _row_bounds(xml, m.start(), m.end())
        if bounds:
            start, end = bounds
            segment = xml[start:end]
        else:
            start, end = m.start(), m.end()
            segment = m.group(0)
        segment = re.sub(r"\[!-- (BEGIN|END) (row|segment)\." + name + " --\\]", "", segment)
        filled = "".join(_fill(segment, item, clear_unknown=False) for item in items)
        xml = xml[:start] + filled + xml[end:]
    return xml


def _image_size(img: Image) -> tuple[int, int] | None:
    """Pixelmaße aus dem PNG- bzw. JPEG-Kopf (für das Seitenverhältnis)."""
    d = img.data
    if d[:8] == b"\x89PNG\r\n\x1a\n" and len(d) >= 24:
        return struct.unpack(">II", d[16:24])
    if d[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(d):
            if d[i] != 0xFF:
                return None
            marker = d[i + 1]
            length = struct.unpack(">H", d[i + 2 : i + 4])[0]
            if marker in (0xC0, 0xC1, 0xC2):
                h, w = struct.unpack(">HH", d[i + 5 : i + 9])
                return w, h
            i += 2 + length
    return None


def image_type(data: bytes) -> str | None:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    return None


def _frame_name(frame: str) -> str | None:
    m = re.match(r'<draw:frame\b[^>]*\bdraw:name="([^"]*)"', frame)
    return m.group(1) if m else None


def _replace_images(
    xml: str, images: Mapping[str, Image | None], new_files: dict[str, Image]
) -> str:
    def repl(m: re.Match) -> str:
        frame = m.group(0)
        name = _frame_name(frame)
        if name not in images:
            return frame
        img = images[name]
        if img is None:
            return ""
        ext = "png" if img.media_type == "image/png" else "jpg"
        path = f"Pictures/auvo_{name}.{ext}"
        new_files[path] = img
        frame = re.sub(r'xlink:href="[^"]*"', f'xlink:href="{path}"', frame, count=1)
        size = _image_size(img)
        width = re.search(r'svg:width="([0-9.]+)([a-z]+)"', frame)
        if size and width and size[0]:
            height = float(width.group(1)) * size[1] / size[0]
            frame = re.sub(
                r'svg:height="[0-9.]+[a-z]+"',
                f'svg:height="{height:.4f}{width.group(2)}"',
                frame,
                count=1,
            )
        return frame

    return _FRAME.sub(repl, xml)


def inspect_template(data: bytes) -> TemplateInfo:
    """Platzhalter, Schleifen und benannte Bilder einer Vorlage (für die Prüfung beim Hochladen)."""
    info = TemplateInfo()
    with _open(data) as zf:
        for part in _PARTS:
            xml = _join_split(zf.read(part).decode("utf-8"))
            for m in _BLOCK.finditer(xml):
                inner = _TAG.sub("", m.group(3))
                info.blocks.setdefault(m.group(2), set()).update(_PLACEHOLDER.findall(inner))
            outside = _BLOCK.sub("", xml)
            info.placeholders.update(_PLACEHOLDER.findall(_TAG.sub("", outside)))
            for frame in _FRAME.findall(xml):
                name = _frame_name(frame)
                if name and "<draw:image" in frame:
                    info.images.add(name)
    return info


def render(
    data: bytes,
    values: Mapping[str, object],
    rows: Mapping[str, Sequence[Mapping[str, object]]] | None = None,
    images: Mapping[str, Image | None] | None = None,
) -> bytes:
    """Vorlage füllen und als neue ODT-Datei zurückgeben."""
    rows = rows or {}
    images = images or {}
    new_files: dict[str, Image] = {}
    out = io.BytesIO()
    with _open(data) as zf, zipfile.ZipFile(out, "w") as target:
        # mimetype muss als erste Datei unkomprimiert stehen
        target.writestr(zipfile.ZipInfo("mimetype"), MIMETYPE, zipfile.ZIP_STORED)
        parts: dict[str, str] = {}
        for part in _PARTS:
            xml = _join_split(zf.read(part).decode("utf-8"))
            xml = _expand_blocks(xml, rows)
            xml = _fill(xml, values, clear_unknown=True)
            parts[part] = _replace_images(xml, images, new_files)
        manifest = zf.read("META-INF/manifest.xml").decode("utf-8")
        # Vorschaubild zeigte die ungefüllte Vorlage: weglassen (auch im Manifest)
        manifest = re.sub(r"\s*<manifest:file-entry[^>]*Thumbnails/[^>]*/>", "", manifest)
        for path, img in new_files.items():
            if f'manifest:full-path="{path}"' not in manifest:
                manifest = manifest.replace(
                    "</manifest:manifest>",
                    f' <manifest:file-entry manifest:full-path="{path}" '
                    f'manifest:media-type="{img.media_type}"/>\n</manifest:manifest>',
                )
        for item in zf.infolist():
            name = item.filename
            if name == "mimetype" or name in new_files:
                continue
            if name in parts:
                content = parts[name].encode("utf-8")
            elif name == "META-INF/manifest.xml":
                content = manifest.encode("utf-8")
            elif name.startswith("Thumbnails/"):
                continue
            else:
                content = zf.read(name)
            target.writestr(name, content, zipfile.ZIP_DEFLATED)
        for path, img in new_files.items():
            target.writestr(path, img.data, zipfile.ZIP_DEFLATED)
    return out.getvalue()
