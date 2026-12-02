import tempfile
import unittest
import zipfile
import json
import subprocess
import contextlib
import io
from xml.etree import ElementTree
from pathlib import Path

from PIL import Image
from engine import (PdfReader, PdfWriter, clean_pdf, images_pdf, compress,
                    text_docx, word_pdf, publish, pdf_word, run)
from pypdf.generic import ArrayObject, DecodedStreamObject, NameObject, DictionaryObject


class ConversionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_image_size_limit_and_format_conversion(self):
        from engine import convert_image

        source = self.root / "照片.png"
        Image.effect_noise((800, 650), 90).convert("RGB").save(source)
        jpg = self.root / "compressed.jpg"
        compress(source, jpg, 90, 0, target_kb=8)
        self.assertLessEqual(jpg.stat().st_size, 8 * 1024)
        with Image.open(jpg) as result:
            self.assertEqual(result.format, "JPEG")

        source = self.root / "透明.png"
        Image.new("RGBA", (80, 40), (0, 50, 255, 0)).save(source)
        for fmt, ext in (("WEBP", "webp"), ("PNG", "png"), ("JPEG", "jpg")):
            out = self.root / ("result." + ext)
            convert_image(source, out, fmt, 40)
            with Image.open(out) as result:
                self.assertEqual(result.size, (40, 20))
                self.assertEqual(result.format, fmt)
                if fmt == "JPEG":
                    self.assertEqual(result.getpixel((0, 0)), (255, 255, 255))
                else:
                    self.assertEqual(result.convert("RGBA").getpixel((0, 0))[3], 0)

    def test_pdf_compression_and_page_images(self):
        from engine import compress_pdf, pdf_images

        photo = self.root / "photo.png"
        Image.effect_noise((1300, 1000), 90).convert("RGB").save(photo)
        original = self.root / "原稿.pdf"
        images_pdf([photo, photo], original)
        before = original.read_bytes()
        reduced = self.root / "reduced.pdf"
        compress_pdf(original, reduced, "small")
        self.assertLess(reduced.stat().st_size, len(before) // 2)
        self.assertEqual(len(PdfReader(reduced).pages), 2)
        self.assertEqual(original.read_bytes(), before)
        rendered = list(pdf_images(reduced, self.root, "2", "PNG", 72))
        self.assertEqual([p.name for p in rendered], ["reduced_第2页.png"])
        with Image.open(rendered[0]) as image:
            self.assertEqual(image.format, "PNG")
            self.assertGreater(image.width, 500)
            self.assertLess(image.convert("L").getextrema()[0], 100)
        with self.assertRaises(ValueError):
            list(pdf_images(reduced, self.root, "3", "JPEG", 72))

    def test_pdf_compression_preserves_precompressed_page_streams(self):
        from engine import compress_pdf, pdf_images

        writer = PdfWriter()
        drawings = (b"0 g 15 20 120 70 re f\n" * 400,
                    b"0 g 30 40 60 120 re f\n" * 400)
        for drawing in drawings:
            page = writer.add_blank_page(200, 300)
            stream = DecodedStreamObject()
            stream.set_data(drawing)
            page[NameObject("/Contents")] = writer._add_object(stream.flate_encode(level=0))
        source = self.root / "precompressed.pdf"
        writer.write(source)
        for profile in ("lossless", "clear", "small"):
            with self.subTest(profile=profile):
                result = self.root / f"{profile}.pdf"
                compress_pdf(source, result, profile)
                self.assertLess(result.stat().st_size, source.stat().st_size)
                self.assertEqual([p.get_contents().get_data() for p in PdfReader(result).pages], list(drawings))
                for path in pdf_images(result, self.root, "", "PNG", 72):
                    with Image.open(path) as image:
                        self.assertEqual(image.convert("L").getextrema(), (0, 255))

    def test_pdf_tools_reject_bad_inputs_and_release_files(self):
        from engine import compress_pdf, pdf_images

        for kind, message in (("empty", "页面"), ("encrypted", "密码"), ("corrupt", "无法读取")):
            path = self.root / (kind + ".pdf")
            if kind == "corrupt":
                path.write_bytes(b"invalid")
            else:
                writer = PdfWriter()
                if kind == "encrypted":
                    writer.add_blank_page(200, 300)
                    writer.encrypt("test")
                writer.write(path)
            with self.subTest(kind=kind):
                try:
                    with self.assertRaisesRegex(ValueError, message):
                        list(pdf_images(path, self.root, "", "PNG", 72))
                    if kind == "empty":
                        with self.assertRaisesRegex(ValueError, "页面"):
                            compress_pdf(path, self.root / "compacted.pdf", "lossless")
                finally:
                    path.rename(path.with_suffix(".checked"))
        self.assertEqual(list(self.root.glob("*.png")), [])
        self.assertFalse((self.root / "compacted.pdf").exists())

    def test_organize_pages_across_documents(self):
        from engine import page_inventory, organize_pdf

        first, second = self.root / "合同.pdf", self.root / "附件.pdf"
        for source, widths in ((first, (200, 210)), (second, (300, 310))):
            writer = PdfWriter()
            for width in widths:
                writer.add_blank_page(width, 400)
            writer.write(source)
        before = {path: path.read_bytes() for path in (first, second)}
        left, right = (page_inventory(path) for path in (first, second))
        pages = [
            dict(path=str(second), stamp=right["stamp"], number=2, rotation=-90),
            dict(path=str(first), stamp=left["stamp"], number=1, rotation=0),
            dict(path=str(second), stamp=right["stamp"], number=1, rotation=90),
            dict(path=str(first), stamp=left["stamp"], number=2, rotation=0),
        ]
        out = self.root / "organized.pdf"
        organize_pdf(pages, "3，1-2", out)
        result = PdfReader(out).pages
        self.assertEqual([int(page.mediabox.width) for page in result], [300, 310, 200])
        self.assertEqual([page.rotation for page in result], [90, 270, 0])
        for path, data in before.items():
            self.assertEqual(path.read_bytes(), data)
        for bad in ("0", "5", "3-1", "1,1", "1,,3"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                organize_pdf(pages, bad, out)
        second.write_bytes(before[second] + b"\n")
        with self.assertRaisesRegex(ValueError, "已变更"):
            organize_pdf(pages, "", out)

    def test_images_and_collision(self):
        photo = self.root / "照片.png"
        Image.new("RGBA", (400, 200), (255, 0, 0, 120)).save(photo)
        result = publish(self.root / "合并.pdf", lambda p: images_pdf([photo, photo], p))
        self.assertEqual(len(PdfReader(result).pages), 2)
        second = publish(result, lambda p: images_pdf([photo], p))
        self.assertNotEqual(result, second)
        self.assertEqual(len(PdfReader(result).pages), 2)
        jpg = self.root / "照片.jpg"
        compress(photo, jpg, 75, 100)
        with Image.open(jpg) as image:
            self.assertEqual(image.size, (100, 50))

    def test_exact_text_watermark(self):
        doc = self.root / "source.docx"
        text_docx(["请保留正文\n内部资料\n包含内部资料的正文"], doc)
        pdf = self.root / "source.pdf"
        word_pdf(doc, pdf, backend="libreoffice")
        result = self.root / "result.pdf"
        clean_pdf(pdf, result, method="text", target="内部资料")
        text = PdfReader(result).pages[0].extract_text()
        self.assertEqual(text.count("内部资料"), 1)
        self.assertIn("包含内部资料的正文", text)
        self.assertIn("请保留正文", text)

    def test_selected_picture_only(self):
        from engine import picture_choices
        photo = self.root / "input.jpg"
        Image.new("RGB", (20, 30), "blue").save(photo)
        source = self.root / "sample.pdf"
        images_pdf([photo], source)
        choices = picture_choices(source)
        self.assertEqual(len(choices), 1)
        result = self.root / "preview.pdf"
        clean_pdf(source, result, preview=True, method="picture", target=choices[0]["key"])
        a, b = PdfReader(result).pages
        self.assertIn(b"Do", a.get_contents().get_data())
        self.assertNotIn(b"Do", b.get_contents().get_data())

    def test_scan_cleanup_keeps_dark_and_colored_marks(self):
        img = Image.new("RGB", (96, 32), (210, 210, 210))
        img.paste((12, 12, 12), (32, 0, 64, 32))
        img.paste((230, 50, 60), (64, 0, 96, 32))
        photo = self.root / "scan.png"
        img.save(photo)
        source = self.root / "source.pdf"
        images_pdf([photo, photo], source)
        output = self.root / "clean.pdf"
        self.assertEqual(clean_pdf(source, output, method="scan"), 2)
        for page in PdfReader(output).pages:
            pixels = page.images[0].image.convert("RGB")
            self.assertEqual(pixels.getpixel((16, 16)), (255, 255, 255))
            self.assertLess(max(pixels.getpixel((48, 16))), 20)
            red, green, _ = pixels.getpixel((80, 16))
            self.assertGreater(red - green, 140)

    def test_watermark_preserves_surrounding_content(self):
        source = self.root / "draft.pdf"
        writer = PdfWriter()
        page = writer.add_blank_page(width=200, height=200)
        stream = DecodedStreamObject()
        stream.set_data(b"0 0 30 30 re f\n/Artifact << /Subtype /Watermark >> BDC q 10 10 10 10 re f Q EMC\n")
        page[NameObject("/Contents")] = writer._add_object(stream)
        writer.write(source)
        clean = self.root / "clean.pdf"
        self.assertEqual(clean_pdf(source, clean), 1)
        data = PdfReader(clean).pages[0].get_contents().get_data()
        self.assertIn(b"30 30 re", data)
        self.assertNotIn(b"Watermark", data)
        preview = self.root / "preview.pdf"
        clean_pdf(source, preview, preview=True)
        pair = PdfReader(preview)
        self.assertEqual(len(pair.pages), 2)
        self.assertIn(b"Watermark", pair.pages[0].get_contents().get_data())
        self.assertNotIn(b"Watermark", pair.pages[1].get_contents().get_data())
        with self.assertRaises(ValueError):
            clean_pdf(clean, self.root / "empty.pdf")

    def test_docx_round_trip(self):
        doc = self.root / "中文文档.docx"
        text_docx(["TypeChange round trip"], doc)
        with zipfile.ZipFile(doc) as package:
            self.assertIn(b"TypeChange round trip", package.read("word/document.xml"))
        pdf = self.root / "中文文档.pdf"
        word_pdf(doc, pdf, backend="libreoffice")
        self.assertIn("TypeChange round trip", PdfReader(pdf).pages[0].extract_text())
        converted = self.root / "converted.docx"
        pdf_word(pdf, converted)
        with zipfile.ZipFile(converted) as package:
            self.assertIn(b"TypeChange round trip", package.read("word/document.xml"))

    def test_word_export_prefers_native_with_libreoffice_fallback(self):
        from unittest.mock import patch

        doc = self.root / "input.docx"
        pdf = self.root / "output.pdf"
        with patch("engine.microsoft_word_pdf", return_value=True) as word, \
                patch("engine.libreoffice_word_pdf") as libreoffice:
            self.assertEqual(word_pdf(doc, pdf), "Microsoft Word")
            word.assert_called_once_with(doc, pdf)
            libreoffice.assert_not_called()
            word.reset_mock()
            self.assertEqual(word_pdf(doc, pdf, backend="libreoffice"), "LibreOffice")
            word.assert_not_called()
            word.return_value = False
            self.assertEqual(word_pdf(doc, pdf), "LibreOffice")
            with self.assertRaisesRegex(ValueError, "Microsoft Word"):
                word_pdf(doc, pdf, backend="word")

    def test_desktop_entry_runs_worker(self):
        image = self.root / "启动验证.png"
        Image.new("RGB", (50, 50)).save(image)
        job = self.root / "job.json"
        job.write_text(json.dumps(dict(mode="compress", files=[str(image)],
            folder=str(self.root), quality=80, limit=40)), encoding="utf-8")
        subprocess.run([str(Path(__file__).with_name("TypeChange.exe").resolve()),
                        "--check-job", str(job)], timeout=30, check=True)
        with Image.open(self.root / "启动验证_压缩.jpg") as result:
            self.assertEqual(result.size, (40, 40))

    def test_blank_separator_in_text_pdf(self):
        doc = self.root / "source.docx"
        text_docx(["第一页 sample", "末页 & <end>"], doc)
        pdf = self.root / "text.pdf"
        word_pdf(doc, pdf, backend="libreoffice")
        pages = PdfReader(pdf).pages
        writer = PdfWriter()
        writer.add_page(pages[0])
        blank = writer.add_blank_page(width=200, height=200)
        stream = DecodedStreamObject()
        stream.set_data(b"q\n1 0 0 1 0 0 cm\nQ\n")
        blank[NameObject("/Contents")] = writer._add_object(stream)
        filled_blank = writer.add_blank_page(width=200, height=200)
        white_background = DecodedStreamObject()
        white_background.set_data(b"1 g 0 0 200 200 re f\n")
        filled_blank[NameObject("/Contents")] = writer._add_object(white_background)
        writer.add_page(pages[1])
        source = self.root / "with-blank.pdf"
        writer.write(source)
        out = self.root / "out.docx"
        pdf_word(source, out)
        with zipfile.ZipFile(out) as package:
            xml = ElementTree.fromstring(package.read("word/document.xml"))
        words = "".join(xml.itertext())
        self.assertIn("第一页", words)
        self.assertIn("<end>", words)
        self.assertEqual(len(xml.findall(".//{*}br")), 3)

    def test_scanned_page_and_failed_merge_leave_no_output(self):
        image = self.root / "scan.png"
        Image.new("RGB", (100, 100), "blue").save(image)
        scan = self.root / "scan.pdf"
        images_pdf([image], scan)
        with self.assertRaisesRegex(ValueError, "OCR"):
            publish(self.root / "scan.docx", lambda p: pdf_word(scan, p))
        with self.assertRaises(OSError):
            publish(self.root / "merge.pdf", lambda p: images_pdf([image, self.root / "missing.png"], p))
        self.assertEqual(set(self.root.iterdir()), {image, scan})

    def test_mixed_batch_and_exif(self):
        corrupt = self.root / "bad.jpg"
        corrupt.write_bytes(b"not an image")
        photo = self.root / "rotated.jpg"
        exif = Image.Exif()
        exif[274] = 6
        Image.new("RGB", (80, 40), "green").save(photo, exif=exif)
        original = photo.read_bytes()
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(ValueError, "bad.jpg"):
            run(dict(mode="compress", folder=self.root, files=[corrupt, photo], quality=80, limit=0))
        with Image.open(self.root / "rotated_压缩.jpg") as saved:
            self.assertEqual(saved.size, (40, 80))
        self.assertFalse((self.root / "bad_压缩.jpg").exists())
        self.assertEqual(photo.read_bytes(), original)

    def test_shared_stream_with_page_specific_watermark(self):
        writer = PdfWriter()
        shared = DecodedStreamObject()
        shared.set_data(b"1 1 5 5 re f\n/Artifact /M BDC 10 10 5 5 re f EMC\n")
        ref = writer._add_object(shared)
        for kind in ("/Watermark", "/Header"):
            page = writer.add_blank_page(width=100, height=100)
            page[NameObject("/Contents")] = ref
            props = DictionaryObject({NameObject("/M"): DictionaryObject({
                NameObject("/Subtype"): NameObject(kind)})})
            page[NameObject("/Resources")] = DictionaryObject({NameObject("/Properties"): props})
        source = self.root / "shared.pdf"
        writer.write(source)
        dest = self.root / "result.pdf"
        self.assertEqual(clean_pdf(source, dest), 1)
        result = PdfReader(dest)
        self.assertNotIn(b"BDC", result.pages[0].get_contents().get_data())
        self.assertIn(b"BDC", result.pages[1].get_contents().get_data())

    def test_annotation_preview_keeps_other_annotation(self):
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        page = writer.add_blank_page(width=100, height=100)
        page[NameObject("/Annots")] = ArrayObject([writer._add_object(DictionaryObject({
            NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject(kind)
        })) for kind in ("/Watermark", "/Text")])
        source = self.root / "annotation.pdf"
        writer.write(source)
        before = source.read_bytes()
        preview = self.root / "preview.pdf"
        clean_pdf(source, preview, preview=True)
        pages = PdfReader(preview).pages
        self.assertEqual(len(pages), 2)
        self.assertEqual([a.get_object()["/Subtype"] for a in pages[0]["/Annots"]], ["/Watermark", "/Text"])
        self.assertEqual([a.get_object()["/Subtype"] for a in pages[1]["/Annots"]], ["/Text"])
        self.assertEqual(source.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
