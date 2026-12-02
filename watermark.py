"""Targeted alternatives for PDFs without standard watermark tags."""
import hashlib
from collections import Counter, defaultdict

from PIL import ImageChops
from pypdf import PdfReader
from pypdf.generic import (ArrayObject, ByteStringObject, ContentStream, DecodedStreamObject,
                           DictionaryObject, NameObject, NumberObject)
from pypdf.generic._font import Font


def targets(page):
    resources = page.get_inherited("/Resources", {})
    objects = resources.get("/XObject")
    return objects.get_object() if objects else {}


def picture_choices(source, images_only=False):
    reader = PdfReader(source)
    with open(source, "rb") as f:
        signature = hashlib.file_digest(f, "sha256").hexdigest()
    choices = {}
    for index, page in enumerate(reader.pages, 1):
        objects = targets(page)
        content = page.get_contents()
        if not objects or content is None:
            continue
        names = Counter(args[0] for args, op in content.operations if op == b"Do")
        for name, count in names.items():
            ref = objects.get(name)
            if not hasattr(ref, "idnum"):
                continue
            obj = ref.get_object()
            kind = obj.get("/Subtype")
            if kind not in ("/Image", "/Form") or (images_only and kind != "/Image"):
                continue
            key = f"{signature}.{ref.idnum}.{ref.generation}"
            if key not in choices:
                desc = f"图片 {obj.get('/Width')}×{obj.get('/Height')}" if kind == "/Image" else "组合图形"
                choices[key] = dict(key=key, description=desc, first=index, hits=0, name=str(name))
            choices[key]["hits"] += count
    ordered = sorted(choices.values(), key=lambda item: -item["hits"])
    for item in ordered:
        item["label"] = "{description} · {name} · 首见第 {first} 页 · 绘制 {hits} 次".format(**item)
    return ordered


def decoded(value, font):
    data = value.original_bytes
    if isinstance(font.encoding, str):
        chars = data.decode(font.encoding, errors="replace")
    else:
        chars = "".join(font.encoding.get(b, chr(b)) for b in data)
    return "".join(font.character_map.get(c, c) for c in chars)


def erase_text(operations, resources, target, cache):
    # At each positioning operation the next glyph starts independently of the
    # previous glyph advance. Only clear a whole matching run between positions.
    font = None
    fonts = resources.get("/Font")
    stack = []
    render = 0
    pending = []
    pieces = []
    count = 0
    for i, (args, op) in enumerate(operations + [([], b"ET")]):
        if op in (b"BT", b"ET", b"Tm", b"Td", b"TD", b"T*", b"'", b'"'):
            if pending and "".join(pieces).strip() == target:
                for j in pending:
                    args0, show = operations[j]
                    empty = ArrayObject() if show == b"TJ" else ByteStringObject(b"")
                    operations[j] = ([*args0[:-1], empty], show)
                count += 1
            pending.clear()
            pieces.clear()
        if op == b"q":
            stack.append((font, render))
        elif op == b"Q" and stack:
            font, render = stack.pop()
        elif op == b"Tr":
            render = int(args[0])
        elif op == b"Tf" and fonts:
            obj = fonts.get_object().get(args[0])
            font = None
            if obj:
                key = id(obj.get_object())
                if key not in cache:
                    cache[key] = Font.from_font_resource(obj.get_object())
                font = cache[key]
        elif op in (b"Tj", b"TJ", b"'", b'"'):
            strings = args[-1] if op == b"TJ" else [args[-1]]
            if font is None or render >= 4:
                pieces.append("\x00")
            else:
                pieces.extend(decoded(v, font) for v in strings if isinstance(v, (str, bytes)))
            pending.append(i)
    return count


def lighten_scan(page, name, obj, writer):
    if any(k in obj for k in ("/SMask", "/Mask", "/ImageMask", "/Decode")):
        raise ValueError("这张图片带透明遮罩或特殊颜色映射，无法按扫描页处理。")
    img = page.images[str(name)].image.convert("RGB")
    # Replace only near-neutral light gray. Pure white stays white, saturated
    # colors and darker strokes do not meet the mask.
    r, g, b = img.split()
    lo = ImageChops.darker(r, ImageChops.darker(g, b))
    hi = ImageChops.lighter(r, ImageChops.lighter(g, b))
    mask = ImageChops.multiply(lo.point(lambda x: 255 if x >= 185 else 0),
                               ImageChops.subtract(hi, lo).point(lambda x: 255 if x <= 12 else 0))
    mask = ImageChops.multiply(mask, lo.point(lambda x: 255 if x < 253 else 0))
    if not mask.getbbox():
        return None
    img.paste("white", (0, 0, *img.size), mask)
    stream = DecodedStreamObject()
    stream.set_data(img.tobytes())
    stream = stream.flate_encode()
    for k, v in {"/Type": "/XObject", "/Subtype": "/Image", "/ColorSpace": "/DeviceRGB"}.items():
        stream[NameObject(k)] = NameObject(v)
    for k, v in {"/Width": img.width, "/Height": img.height, "/BitsPerComponent": 8}.items():
        stream[NameObject(k)] = NumberObject(v)
    return writer._add_object(stream)


def remove_tiles(operations, resources):
    """Find repeated translucent drawings at different positions in a two-dimensional grid."""
    allowed = {b"q", b"Q", b"gs", b"rg", b"g", b"k", b"m", b"l", b"c",
               b"v", b"y", b"h", b"re", b"f", b"f*", b"F"}
    fills = {b"f", b"f*", b"F"}
    states = resources.get("/ExtGState")
    if not states:
        return operations, 0
    states = states.get_object()
    groups = defaultdict(list)
    stack = []
    alpha, font, render = 1, None, 0
    low_fills = set()
    for i, (args, op) in enumerate(operations):
        if op == b"gs":
            state = states.get(args[0])
            alpha = float(state.get_object().get("/ca", alpha)) if state else 1
        elif op == b"Tf":
            font = tuple(args)
        elif op == b"Tr":
            render = int(args[0])
        elif op in fills and 0 < alpha <= 0.25:
            low_fills.add(i)
        elif op == b"q":
            stack.append((i, alpha, font, render))
        elif op == b"Q" and stack:
            start, alpha, font, render = stack.pop()
            if i < start + 4 or operations[start + 1][1] != b"cm":
                continue
            matrix = operations[start + 1][0]
            block = operations[start + 2:i]
            if not all(o in allowed for _, o in block):
                continue
            painted = [j for j in range(start + 2, i) if operations[j][1] in fills]
            if not painted or not all(j in low_fills for j in painted):
                continue
            digest = hashlib.sha256(repr(block).encode()).digest()
            key = ("path", tuple(matrix[:4]), digest)
            groups[key].append((start, i, tuple(matrix[4:])))
        elif op == b"Tj" and i and i + 1 < len(operations) and 0 < alpha <= 0.25 and render == 0:
            matrix, prev = operations[i - 1]
            if prev != b"Tm" or operations[i + 1][1] not in (b"Tm", b"ET"):
                continue
            if abs(matrix[1]) < 0.1 or abs(matrix[2]) < 0.1:
                continue
            key = ("text", font, tuple(matrix[:4]), args[0].original_bytes)
            groups[key].append((i, i, tuple(matrix[4:])))
    dropped = set()
    hits = 0
    for instances in groups.values():
        positions = {(round(x, 1), round(y, 1)) for _, _, (x, y) in instances}
        if len(positions) < 6 or min(len(set(axis)) for axis in zip(*positions)) < 2:
            continue
        for start, end, _ in instances:
            dropped.update(range(start, end + 1))
        hits += len(instances)
    return [entry for i, entry in enumerate(operations) if i not in dropped], hits


def targeted_page(page, original, writer, method, target, cache):
    stream = page.get_contents()
    if stream is None:
        return 0
    operations = list(stream.operations)
    resources = page.get_inherited("/Resources", {})
    if method == "tiles":
        operations, count = remove_tiles(operations, resources)
    elif method == "text":
        count = erase_text(operations, resources, target, cache)
    else:
        objects = targets(original)
        if method == "scan":
            drawings = [args[0] for args, op in operations if op == b"Do"]
            if len(drawings) != 1 or drawings[0] not in objects:
                return 0
            ref = objects.get(drawings[0])
            if not hasattr(ref, "idnum") or ref.get_object().get("/Subtype") != "/Image":
                return 0
            target = (ref.idnum, ref.generation)
        matches = {name for name, ref in objects.items() if hasattr(ref, "idnum")
                   and (ref.idnum, ref.generation) == target}
        count = sum(op == b"Do" and args[0] in matches for args, op in operations)
        if count and method == "picture":
            operations = [(args, op) for args, op in operations if not (op == b"Do" and args[0] in matches)]
        elif count:
            first = next(iter(matches))
            if target not in cache:
                cache[target] = lighten_scan(original, first, objects[first], writer)
            if cache[target] is None:
                return 0
            new_objects = DictionaryObject(targets(page))
            for name in matches:
                new_objects[name] = cache[target]
            resources = DictionaryObject(resources)
            resources[NameObject("/XObject")] = new_objects
            page[NameObject("/Resources")] = resources
            return count
    if count:
        updated = ContentStream(None, writer)
        updated.operations = operations
        page[NameObject("/Contents")] = writer._add_object(updated)
    return count
