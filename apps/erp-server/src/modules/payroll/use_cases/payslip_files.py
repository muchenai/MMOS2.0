"""私有文件渲染：离线中文栅格、可独立打开的 PDF/PNG、显式类型的 Excel。"""

import os
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from django.conf import settings
from openpyxl import Workbook
from openpyxl.styles import Font
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

from .payslip_projection import GROUPS, NUMERIC

FILE_BYTE_LIMIT = 100_000_000


class FileUnavailable(Exception):
    """仅返回预定义错误码，不把输入行或文件内容写入任务日志。"""


_LINUX_CJK_FONT_CHOICES = (
    (Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"), 2),
    (Path("/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf"), 0),
    (Path("/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc"), 2),
    (Path("/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc"), 2),
    (Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"), 2),
    (Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"), 0),
    (Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"), 0),
    (Path("/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf"), 0),
)
_LINUX_CJK_FONT_GLOBS = (
    "*NotoSansCJK*.ttc",
    "*NotoSansCJK*.otf",
    "*NotoSansCJK*.ttf",
    "*SourceHanSans*.ttc",
    "*SourceHanSans*.otf",
    "*wqy*.ttc",
    "*wqy*.ttf",
)


def _font_source():
    configured = getattr(settings, "PAYROLL_PAYSLIP_FONT_PATH", "") or os.getenv(
        "PAYROLL_PAYSLIP_FONT_PATH"
    )
    if configured:
        choices = [(Path(configured), 0)]
    else:
        choices = [
            *_LINUX_CJK_FONT_CHOICES,
            (Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/msyh.ttc", 0),
            (Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/simsun.ttc", 0),
        ]
    for path, index in choices:
        if path.is_file():
            return str(path), index
    if not configured:
        linux_fonts = Path("/usr/share/fonts")
        if linux_fonts.is_dir():
            seen = {p for p, _ in choices}
            for pattern in _LINUX_CJK_FONT_GLOBS:
                for candidate in sorted(linux_fonts.rglob(pattern)):
                    if candidate in seen or not candidate.is_file():
                        continue
                    seen.add(candidate)
                    index = (
                        2 if candidate.suffix.lower() == ".ttc" and "CJK" in candidate.name else 0
                    )
                    return str(candidate), index
    raise FileUnavailable("FONT_UNAVAILABLE")


@lru_cache(maxsize=8)
def _font(path, index, size):
    try:
        return ImageFont.truetype(path, size=size, index=index)
    except OSError:
        if index != 0:
            try:
                return ImageFont.truetype(path, size=size, index=0)
            except OSError:
                pass
        raise FileUnavailable("FONT_UNAVAILABLE") from None


@lru_cache(maxsize=8192)
def _glyph(font, char):
    mask = font.getmask(char)
    missing = font.getmask("\U0010ffff")
    return mask.size != missing.size or bytes(mask) != bytes(missing)


def _lines(value, font, width):
    line = ""
    for char in value:
        if char.isspace():
            char = " "
        elif not _glyph(font, char):
            raise FileUnavailable("FONT_MISSING_GLYPH")
        if line and font.getlength(line + char) > width:
            yield line
            line = ""
        line += char
    if line:
        yield line


def _slip_image(slip):
    path, index = _font_source()
    font, heading = _font(path, index, 23), _font(path, index, 32)
    rows = []

    def add(value, *, strong=False):
        f = heading if strong else font
        rows.extend((line, f, strong) for line in _lines(value, f, 980))

    add(
        f"{slip.month} 个人工资条 · V{slip.version}" + (" 更正版" if slip.version > 1 else ""),
        strong=True,
    )
    if slip.employee_reason:
        add("更正说明：" + slip.employee_reason)
    for group in slip.employee_groups:
        add(group["title"], strong=True)
        for item in group["items"]:
            add(f"{item['label']}：{item['value']}")
    height = 60 + sum(51 if strong else 34 for _, _, strong in rows)
    image = Image.new("L", (1050, height), 255)
    draw = ImageDraw.Draw(image)
    y = 26
    for line, f, strong in rows:
        draw.text((30 if strong else 48, y), line, font=f, fill=20)
        y += 51 if strong else 34
    return image


def slip_file(slip, file_format):
    image = _slip_image(slip)
    out = BytesIO()
    if file_format == "PNG":
        image.save(out, "PNG", optimize=False)
    elif file_format == "PDF":
        # 同一张离线字形图，以无损 Flate 嵌入 PDF；查看方不需安装中文字体。
        writer = PdfWriter()
        w, h = image.width * 0.52, image.height * 0.52
        page = writer.add_blank_page(w, h)
        pixels = DecodedStreamObject()
        pixels.set_data(image.tobytes())
        pixels = pixels.flate_encode()
        pixels.update(
            {
                NameObject("/Type"): NameObject("/XObject"),
                NameObject("/Subtype"): NameObject("/Image"),
                NameObject("/Width"): NumberObject(image.width),
                NameObject("/Height"): NumberObject(image.height),
                NameObject("/ColorSpace"): NameObject("/DeviceGray"),
                NameObject("/BitsPerComponent"): NumberObject(8),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {
                NameObject("/XObject"): DictionaryObject(
                    {NameObject("/Slip"): writer._add_object(pixels)}
                )
            }
        )
        commands = DecodedStreamObject()
        commands.set_data(f"q {w:.3f} 0 0 {h:.3f} 0 0 cm /Slip Do Q".encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(commands)
        writer.write(out)
    else:
        raise FileUnavailable("INVALID_FORMAT")
    image.close()
    return out.getvalue()


def excel_row(ws, values, *, header=False):
    from openpyxl.cell import WriteOnlyCell

    cells = [WriteOnlyCell(ws, value) for value in values]
    for cell in cells:
        # 身份/账号始终是文本（含前导零）；数据即便以等号开头也不是公式。
        if isinstance(cell.value, str):
            cell.data_type = "s"
        if header:
            cell.font = Font(bold=True)
    ws.append(cells)


def workbook_bytes(book):
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def excel_number(value):
    from decimal import Decimal

    number = Decimal(value)
    # 超过 Excel 的 15 位有效数字时保留原始十进制文本，不伪造精度。
    return number if len(number.as_tuple().digits) <= 15 else str(value)


def employee_summary(slips):
    book = Workbook()
    ws = book.active
    ws.title = "工资条明细"
    present = {i["key"] for s in slips for g in s.employee_groups for i in g["items"]}
    fields = [(key, title) for _, fields in GROUPS for key, title in fields if key in present]
    excel_row(ws, ["归属月", "出具版本", "更正说明", *[label for _, label in fields]], header=True)
    for s in slips:
        vals = {i["key"]: i["value"] for g in s.employee_groups for i in g["items"]}
        excel_row(
            ws,
            [
                s.month,
                s.version,
                s.employee_reason,
                *[
                    excel_number(vals[k]) if k in NUMERIC and k in vals else vals.get(k)
                    for k, _ in fields
                ],
            ],
        )
    ws.freeze_panes = "D2"
    return workbook_bytes(book)


def employee_files(job, slips):
    stem = f"payslips-{job.month}-{job.pk}"
    if job.kind == "SINGLE":
        return f"{stem}.{job.file_format.lower()}", slip_file(slips[0], job.file_format)
    table = employee_summary(slips)
    if job.kind == "EXCEL":
        return f"{stem}.xlsx", table
    out = BytesIO()
    with ZipFile(out, "w", compression=ZIP_DEFLATED) as archive:
        for slip in slips:
            # 主键而非姓名作路径，重名、斜线和同工号都不会覆盖别人的文件。
            archive.writestr(
                f"工资条/{slip.person_id}-V{slip.version}.{job.file_format.lower()}",
                slip_file(slip, job.file_format),
            )
            if out.tell() > FILE_BYTE_LIMIT:
                raise FileUnavailable("EXPORT_TOO_LARGE")
        archive.writestr("工资条汇总.xlsx", table)
    return f"{stem}.zip", out.getvalue()
