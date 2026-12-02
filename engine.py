import argparse
import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import warnings
import zipfile
from contextlib import ExitStack, closing, suppress
from pathlib import Path
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parent / "vendor"))
from PIL import Image, ImageOps
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, ContentStream, NameObject
from watermark import picture_choices, targeted_page

warnings.simplefilter("error", Image.DecompressionBombWarning)


def publish(target, produce):
    """Finish the output first, then publish without replacing an existing file on Windows."""
    # A file moved out of a private temp directory retains that directory's
    # Windows ACL. Stage beside the destination to inherit its access rules.
    fd, name = tempfile.mkstemp(dir=target.parent, prefix=".typechange-", suffix=target.suffix)
    os.close(fd)
    staged = Path(name)
    try:
        produce(staged)
        if not staged.is_file() or not staged.stat().st_size:
            raise ValueError("转换器没有生成文件。")
        candidate = target
        index = 1
        while True:
            try:
                staged.rename(candidate)
                return candidate
            except FileExistsError:
                index += 1
                candidate = target.with_name(f"{target.stem} ({index}){target.suffix}")
    finally:
        staged.unlink(missing_ok=True)


def load_image(path, limit, keep_alpha=False):
    with Image.open(path) as source:
        if getattr(source, "n_frames", 1) > 1:
            raise ValueError(f"{path.name} 是多帧图片，请先导出需要的帧。")
        img = ImageOps.exif_transpose(source)
        if limit:
            img.thumbnail((limit, limit), Image.Resampling.LANCZOS)
        if img.has_transparency_data:
            rgba = img.convert("RGBA")
            if keep_alpha:
                return rgba
            base = Image.new("RGB", img.size, "white")
            base.paste(rgba, mask=rgba.getchannel("A"))
            return base
        return img.convert("RGB")


def open_rgb(path, limit=0):
    return load_image(path, limit)


def jpeg_bytes(image, quality):
    with io.BytesIO() as buffer:
        image.save(buffer, format="JPEG", quality=quality, optimize=True)
        return buffer.getvalue()


def compress(source, dest, quality, limit, target_kb=0):
    with open_rgb(source, limit) as image:
        if not target_kb:
            image.save(dest, format="JPEG", quality=quality, optimize=True)
            return
        max_bytes = target_kb * 1024
        trial = image.copy()
        try:
            while True:
                best = None
                low, high = 1, quality
                while low <= high:
                    middle = (low + high) // 2
                    encoded = jpeg_bytes(trial, middle)
                    if len(encoded) <= max_bytes:
                        best = encoded
                        low = middle + 1
                    else:
                        high = middle - 1
                if best is not None:
                    dest.write_bytes(best)
                    return
                if trial.size == (1, 1):
                    raise ValueError("无法压缩到指定大小，请提高大小上限。")
                scale = min(0.85, math.sqrt(max_bytes / len(encoded)) * 0.95)
                smaller = trial.resize(tuple(max(1, int(size * scale)) for size in trial.size),
                                       Image.Resampling.LANCZOS)
                trial.close()
                trial = smaller
        finally:
            trial.close()


IMAGE_EXTENSIONS = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}


def convert_image(source, dest, fmt, limit):
    with load_image(source, limit, keep_alpha=fmt != "JPEG") as image:
        settings = {"JPEG": {"quality": 90, "optimize": True},
                    "WEBP": {"lossless": True}, "PNG": {"optimize": True}}
        image.save(dest, format=fmt, **settings[fmt])


def pdf_images(source, folder, spec, fmt, dpi):
    import pypdfium2 as pdfium
    from pypdfium2 import raw

    scale = dpi / 72
    with ExitStack() as stack:
        # Close our own stream even if the renderer fails during construction.
        stream = stack.enter_context(source.open("rb"))
        try:
            document = stack.enter_context(pdfium.PdfDocument(stream))
        except pdfium.PdfiumError as exc:
            if exc.err_code == raw.FPDF_ERR_PASSWORD:
                raise ValueError("PDF 有打开密码。请先在阅读器中解锁并另存副本。") from exc
            if exc.err_code == raw.FPDF_ERR_SUCCESS:
                raise ValueError("无法读取 PDF 的页面，文件可能没有页面。") from exc
            raise ValueError("无法读取 PDF，请检查文件是否损坏。") from exc
        document.init_forms()
        if not len(document):
            raise ValueError("PDF 没有可导出的页面。")
        for index in selected_positions(spec, len(document)):
            page = document[index]
            try:
                width, height = page.get_size()
                if math.ceil(width * scale) * math.ceil(height * scale) > 40_000_000:
                    raise ValueError(f"第 {index + 1} 页的像素过多，请降低 DPI。")
                bitmap = page.render(scale=scale)
                try:
                    with bitmap.to_pil().convert("RGB") as image:
                        path = folder / f"{source.stem}_第{index + 1}页.{IMAGE_EXTENSIONS[fmt]}"
                        settings = {"quality": 90} if fmt == "JPEG" else {}
                        yield publish(path, lambda out: image.save(out, fmt, dpi=(dpi, dpi), **settings))
                finally:
                    bitmap.close()
            finally:
                page.close()


def shrink_pdf_images(page, seen, max_edge, quality):
    # Restrict re-encoding to ordinary opaque RGB / grayscale image streams.
    allowed = {"/Type", "/Subtype", "/Width", "/Height", "/BitsPerComponent",
               "/ColorSpace", "/Filter", "/DecodeParms", "/Length"}
    for key in page.images.keys():
        name = tuple(key) if isinstance(key, list) else key
        if isinstance(name, str) and name.startswith("~"):
            continue
        try:
            item = page.images[name]
        except (OSError, ValueError, NotImplementedError):
            continue
        ref = item.indirect_reference
        if ref is None or ref.idnum in seen or item.image is None:
            continue
        seen.add(ref.idnum)
        obj = ref.get_object()
        if (set(obj) - allowed or obj.get("/BitsPerComponent") != 8 or
                obj.get("/ColorSpace") not in ("/DeviceGray", "/DeviceRGB") or
                item.image.mode not in ("L", "RGB")):
            continue
        with item.image.copy() as img:
            img.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
            if len(jpeg_bytes(img, quality)) < len(obj._data):
                item.replace(img, quality=quality, optimize=True)


def compress_pdf(source, dest, profile):
    profiles = {"lossless": None, "clear": (2400, 86), "small": (1400, 62)}
    image_settings = profiles[profile]
    with source.open("rb") as stream:
        writer = PdfWriter(clone_from=read_page_source(stream))
        seen = set()
        for page in writer.pages:
            if image_settings:
                shrink_pdf_images(page, seen, *image_settings)
            content = page.get_contents()
            if content is not None:
                # Assign a new stream so other pages sharing the original stay intact.
                encoded = content.flate_encode(level=9)
                original = page["/Contents"]
                streams = original if isinstance(original, ArrayObject) else [original]
                if len(encoded._data) < sum(len(s.get_object()._data) for s in streams):
                    page[NameObject("/Contents")] = writer._add_object(encoded)
        # Discard old streams before deduplication. If pypdf does both in a
        # single pass, it can redirect a page to an old stream and then discard
        # that stream using reference counts from before the redirect.
        writer.compress_identical_objects(remove_duplicates=False)
        writer.compress_identical_objects(remove_unreferenced=False)
        writer.write(dest)
        if dest.stat().st_size >= source.stat().st_size:
            stream.seek(0)
            with dest.open("wb") as final:
                shutil.copyfileobj(stream, final)


def size_change(before, after):
    return f"{before / 1024:,.1f} KB → {after / 1024:,.1f} KB"


def images_pdf(files, dest):
    writer = PdfWriter()
    for path in files:
        with io.BytesIO() as buf, open_rgb(path) as image:
            image.save(buf, format="PDF", resolution=150, quality=92)
            buf.seek(0)
            writer.add_page(PdfReader(buf).pages[0])
    writer.write(dest)


def microsoft_word_pdf(source, dest):
    try:
        import pywintypes
        import win32com.client
    except ImportError:
        return False
    try:
        app = win32com.client.DispatchEx("Word.Application")
    except pywintypes.com_error as exc:
        if exc.hresult & 0xFFFFFFFF in (0x80040154, 0x800401F3):
            return False
        raise ValueError("Microsoft Word 无法启动。请检查 Word 是否能正常打开，或手动选择 LibreOffice。") from exc
    document = None
    try:
        app.Visible = False
        app.DisplayAlerts = 0
        security = app.AutomationSecurity
        app.AutomationSecurity = 3  # Disable document macros during automation.
        try:
            document = app.Documents.Open(
                str(source.resolve()), ConfirmConversions=False, ReadOnly=True,
                AddToRecentFiles=False, PasswordDocument=os.urandom(16).hex(),
                Visible=False, NoEncodingDialog=True)
        finally:
            app.AutomationSecurity = security
        document.ExportAsFixedFormat(str(dest.resolve()), 17)
        return True
    except pywintypes.com_error as exc:
        detail = exc.excepinfo[2] if exc.excepinfo else None
        raise ValueError(f"Microsoft Word 导出失败。{detail or '请检查文件是否受保护或损坏。'}") from exc
    finally:
        if document is not None:
            with suppress(pywintypes.com_error):
                document.Close(False)
        with suppress(pywintypes.com_error):
            app.Quit(False)


def word_pdf(source, dest, backend="auto"):
    if backend not in ("auto", "word", "libreoffice"):
        raise ValueError("请选择有效的 Word 转 PDF 导出方式。")
    if backend != "libreoffice" and microsoft_word_pdf(source, dest):
        return "Microsoft Word"
    if backend == "word":
        raise ValueError("原生导出需要桌面版 Microsoft Word 和 Python 的 pywin32 组件。")
    libreoffice_word_pdf(source, dest)
    return "LibreOffice"


def libreoffice_word_pdf(source, dest):
    binary = shutil.which("soffice.com") or str(Path(os.environ["ProgramFiles"]) / "LibreOffice/program/soffice.com")
    if not Path(binary).is_file():
        raise ValueError("Word 转 PDF 需要可用的 Microsoft Word 或 LibreOffice。")
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        profile = (folder / "profile").as_uri()
        subprocess.run([binary, f"-env:UserInstallation={profile}", "--headless", "--convert-to",
                        "pdf:writer_pdf_Export", "--outdir", temp, str(source.resolve())],
                       check=True, capture_output=True, timeout=180,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        generated = folder / (source.stem + ".pdf")
        if not generated.is_file():
            raise ValueError("LibreOffice 无法读取此文档，请检查文档是否加密或损坏。")
        shutil.copyfile(generated, dest)


def text_docx(pages, dest):
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
    content_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as package:
        package.writestr("[Content_Types].xml", f'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="{content_type}"/></Types>')
        package.writestr("_rels/.rels", f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{rel}" Target="word/document.xml"/></Relationships>')
        with package.open("word/document.xml", "w") as out:
            out.write(f'<w:document xmlns:w="{ns}"><w:body>'.encode())
            for index, page in enumerate(pages):
                if index:
                    out.write(b'<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
                for line in page.splitlines():
                    line = re.sub(r"[\x00-\x08\x0b-\x1f\ud800-\udfff\ufffe\uffff]", "", line)
                    out.write(f'<w:p><w:r><w:t xml:space="preserve">{escape(line)}</w:t></w:r></w:p>'.encode())
            out.write(b"</w:body></w:document>")


def pdf_word(source, dest):
    paint_ops = {b"Do", b"INLINE IMAGE", b"sh", b"S", b"s", b"f", b"F", b"f*",
                 b"B", b"B*", b"b", b"b*", b"Tj", b"TJ", b"'", b'"'}
    with ExitStack() as stack:
        reader = read_page_source(stack.enter_context(source.open("rb")))
        rendered = None

        def paragraphs():
            nonlocal rendered
            for index, page in enumerate(reader.pages):
                value = page.extract_text() or ""
                if not value.strip():
                    contents = page.get_contents()
                    if contents is not None and any(op in paint_ops for _, op in contents.operations):
                        if rendered is None:
                            import pypdfium2 as pdfium
                            stream = stack.enter_context(source.open("rb"))
                            rendered = stack.enter_context(pdfium.PdfDocument(stream))
                            rendered.init_forms()
                        if not page_is_visually_blank(rendered, index):
                            raise ValueError(f"第 {index + 1} 页没有可提取文字，可能需要 OCR。")
                yield value

        text_docx(paragraphs(), dest)


def page_is_visually_blank(document, index):
    # Some exporters paint a white background even on an empty separator page.
    with closing(document[index]) as page:
        width, height = page.get_size()
        scale = min(1, 1600 / max(1, width, height))
        with closing(page.render(scale=scale)) as bitmap:
            return all(low == 255 for low, _ in bitmap.to_pil().getextrema()[:3])


def remove_marks(page, writer):
    count = 0
    annotations = page.get("/Annots")
    if annotations:
        kept = ArrayObject()
        for item in annotations.get_object():
            if item.get_object().get("/Subtype") == "/Watermark":
                count += 1
            else:
                kept.append(item)
        page[NameObject("/Annots")] = kept
    content = page.get_contents()
    if content is None:
        return count
    props = page.get("/Resources", {}).get_object().get("/Properties") if "/Resources" in page else None
    kept = []
    depth = 0
    blocks = 0
    for args, op in content.operations:
        if depth:
            depth += int(op in (b"BDC", b"BMC")) - int(op == b"EMC")
            continue
        if op == b"BDC" and len(args) == 2 and args[0] == "/Artifact":
            spec = args[1]
            if isinstance(spec, NameObject) and props:
                spec = props.get_object().get(spec)
            spec = spec.get_object() if spec is not None else None
            if hasattr(spec, "get") and spec.get("/Subtype") == "/Watermark":
                depth = 1
                blocks += 1
                continue
        kept.append((args, op))
    if depth:
        raise ValueError("PDF 水印标记不完整，已停止处理。")
    if blocks:
        stream = ContentStream(None, writer)
        stream.operations = kept
        # Other pages may refer to the old stream with different /Properties.
        page[NameObject("/Contents")] = writer._add_object(stream)
    return count + blocks


def clean_pdf(source, dest, preview=False, method="standard", target=""):
    if method not in ("standard", "text", "picture", "scan", "tiles"):
        raise ValueError("请选择有效的去水印方案。")
    target = target.strip()
    if method == "text" and not target:
        raise ValueError("请输入水印的完整文字。")
    if method == "picture":
        if not any(item["key"] == target for item in picture_choices(source)):
            raise ValueError("请为当前 PDF 重新识别并选择要移除的对象。")
        _, number, generation = target.split(".")
        target = (int(number), int(generation))
    reader = PdfReader(source)
    writer = PdfWriter(clone_from=reader)
    total = 0
    cache = {}
    for index, page in enumerate(writer.pages):
        found = (remove_marks(page, writer) if method == "standard" else
                 targeted_page(page, reader.pages[index], writer, method, target, cache))
        total += found
        if preview and found:
            result = PdfWriter()
            result.add_page(reader.pages[index])
            result.add_page(page)
            result.write(dest)
            return found
    if not total:
        messages = {"standard": "未发现标准标记，可改用文字、图片或扫描页方案。",
                    "text": "未匹配独立文字行。请核对文字，或尝试识别组合图形。",
                    "picture": "未匹配所选对象，请重新识别。",
                    "scan": "未找到可处理的单图页面或浅灰像素。",
                    "tiles": "未发现多位置重复的半透明矢量图形或斜向文字。"}
        raise ValueError(messages[method])
    writer.write(dest)
    return total


def read_page_source(stream):
    reader = PdfReader(stream)
    if reader.is_encrypted:
        raise ValueError("请先在 PDF 阅读器中将加密文件另存为未加密副本。")
    if not len(reader.pages):
        raise ValueError("PDF 没有可处理的页面。")
    return reader


def page_inventory(path):
    with path.open("rb") as stream:
        stamp = hashlib.file_digest(stream, "sha256").hexdigest()
        stream.seek(0)
        rotations = [page.rotation for page in read_page_source(stream).pages]
    return dict(path=str(path), stamp=stamp, rotations=rotations)


def selected_positions(spec, count):
    if not spec.strip():
        return range(count)
    positions = {}
    for part in re.split(r"[,，、]", spec):
        match = re.fullmatch(r"\s*([0-9]+)(?:\s*[-－–]\s*([0-9]+))?\s*", part)
        if not match:
            raise ValueError("页码格式无效。请用 1, 3-5 这样的格式。")
        start = int(match[1])
        end = int(match[2]) if match[2] else start
        if not 1 <= start <= end <= count:
            raise ValueError(f"页码需在 1 至 {count} 之间，区间请按升序填写。")
        for idx in range(start - 1, end):
            if idx in positions:
                raise ValueError(f"页码 {idx + 1} 重复，请只填写一次。")
            positions[idx] = None
    return positions


def organize_pdf(pages, spec, dest):
    if not pages:
        raise ValueError("请先添加要导出的页面。")
    positions = selected_positions(spec, len(pages))
    writer = PdfWriter()
    sources = {}
    with ExitStack() as stack:
        for index in positions:
            item = pages[index]
            source = Path(item["path"])
            if source not in sources:
                stream = stack.enter_context(source.open("rb"))
                stamp = hashlib.file_digest(stream, "sha256").hexdigest()
                stream.seek(0)
                sources[source] = (stamp, read_page_source(stream))
            stamp, reader = sources[source]
            if stamp != item["stamp"]:
                raise ValueError(f"{source.name} 已变更，请移除该文件的页面后重新添加。")
            number, turns = item["number"], item["rotation"]
            if not 1 <= number <= len(reader.pages) or turns % 90:
                raise ValueError(f"{source.name} 的页码或旋转角度无效。")
            page = writer.add_page(reader.pages[number - 1])
            if turns:
                page.rotation = (page.rotation + turns) % 360
        writer.write(dest)


def run(job):
    files = [Path(f) for f in job["files"]]
    folder = Path(job["folder"])
    mode = job["mode"]
    if mode == "organize-list":
        sources, errors = [], []
        for source in files:
            try:
                sources.append(page_inventory(source))
            except Exception as exc:
                errors.append(f"{source.name} — {exc}")
        print(json.dumps(dict(sources=sources, errors=errors), ensure_ascii=False))
        return
    if mode == "organize":
        pages = job["pages"]
        target = folder / (Path(pages[0]["path"]).stem + "_页面整理.pdf")
        print(publish(target, lambda out: organize_pdf(pages, job["pageRange"], out)), flush=True)
        return
    if mode == "inspect":
        print(json.dumps(picture_choices(files[0]), ensure_ascii=False))
        return
    if mode == "images":
        print(publish(folder / (files[0].stem + "_合并.pdf"), lambda p: images_pdf(files, p)), flush=True)
        return
    failures = []
    for source in files:
        try:
            if mode == "compress":
                out = publish(folder / (source.stem + "_压缩.jpg"), lambda p: compress(
                    source, p, job["quality"], job["limit"], job.get("targetKb", 0)))
                print(f"{source.name} · {size_change(source.stat().st_size, out.stat().st_size)}", flush=True)
            elif mode == "image-convert":
                fmt = job["imageFormat"]
                out = publish(folder / f"{source.stem}_转换.{IMAGE_EXTENSIONS[fmt]}",
                              lambda p: convert_image(source, p, fmt, job["imageLimit"]))
            elif mode == "pdf-images":
                for output in pdf_images(source, folder, job["pageRange"], job["pageFormat"], job["dpi"]):
                    print(output, flush=True)
                continue
            elif mode == "pdf-compress":
                out = publish(folder / (source.stem + "_压缩.pdf"),
                              lambda p: compress_pdf(source, p, job["pdfProfile"]))
                before, after = source.stat().st_size, out.stat().st_size
                status = " · 已保留原文件大小" if before == after else f" · 减少 {1 - after / before:.0%}"
                print(f"{source.name} · {size_change(before, after)}{status}", flush=True)
            elif mode == "word":
                backend = job.get("wordBackend", "auto")
                out = publish(folder / (source.stem + ".pdf"), lambda p: print(
                    f"{source.name} · {word_pdf(source, p, backend)} 导出", flush=True))
            elif mode == "pdf":
                out = publish(folder / (source.stem + ".docx"), lambda p: pdf_word(source, p))
            elif mode in ("clean", "preview"):
                suffix = "_对照.pdf" if mode == "preview" else "_去水印.pdf"
                out = publish(folder / (source.stem + suffix), lambda p: clean_pdf(
                    source, p, mode == "preview", job.get("method", "standard"), job.get("target", "")))
            else:
                raise ValueError("未知操作")
            print(out, flush=True)
        except Exception as exc:
            failures.append(f"{source.name} — {exc}")
    if failures:
        raise ValueError("\n".join(failures))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        run(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8-sig")))
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
