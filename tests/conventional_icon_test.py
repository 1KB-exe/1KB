#!/usr/bin/env python3
"""Generate and verify the authored multi-image conventional icon fixture."""
import argparse
import binascii
import struct
import zlib
from pathlib import Path


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", binascii.crc32(kind + data) & 0xffffffff)


def rgba_pixels(width, height, seed, hidden=False):
    pixels = bytearray()
    for y in range(height):
        for x in range(width):
            alpha = 0 if hidden and x == 0 and y == 0 else (64 + (x * 17 + y * 29 + seed) % 192)
            pixels += bytes(((x * 31 + seed) & 255, (y * 47 + seed * 3) & 255, ((x + y) * 19 + seed * 7) & 255, alpha))
    return bytes(pixels)


def rgba_png(width, height, pixels):
    rows = b"".join(b"\0" + pixels[y * width * 4:(y + 1) * width * 4] for y in range(height))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b"")


def indexed_png(width, height):
    rows = b"".join(b"\0" + bytes((x + y) & 1 for x in range(width)) for y in range(height))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 3, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
            chunk(b"PLTE", b"\x10\x20\x30\xd0\xe0\xf0") + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))


def rgba_dib(width, height, pixels):
    header = struct.pack("<IiiHHIIiiII", 40, width, height * 2, 1, 32, 0, width * height * 4, 0, 0, 0, 0)
    rows = bytearray()
    for y in reversed(range(height)):
        for x in range(width):
            red, green, blue, alpha = pixels[(y * width + x) * 4:(y * width + x + 1) * 4]
            rows += bytes((blue, green, red, alpha))
    mask = bytes(((width + 31) // 32) * 4 * height)
    return header + rows + mask


def fixture_pixels():
    return {
        16: rgba_pixels(16, 16, 1, True),
        32: rgba_pixels(32, 32, 2),
        48: rgba_pixels(48, 48, 3),
        256: rgba_pixels(256, 256, 4),
    }


def generate(directory):
    directory.mkdir(parents=True, exist_ok=True)
    images = [
        (101, 16, 16, 32, rgba_png(16, 16, fixture_pixels()[16])),
        (102, 32, 32, 8, indexed_png(32, 32)),
        (103, 32, 32, 32, rgba_png(32, 32, fixture_pixels()[32])),
        (104, 48, 48, 32, rgba_dib(48, 48, fixture_pixels()[48])),
        (105, 256, 256, 32, rgba_png(256, 256, fixture_pixels()[256])),
        (106, 24, 16, 32, rgba_png(24, 16, rgba_pixels(24, 16, 5))),
        (107, 300, 300, 32, rgba_png(300, 300, rgba_pixels(300, 300, 6))),
        (108, 64, 64, 32, rgba_png(64, 64, rgba_pixels(64, 64, 7))),
        (109, 96, 96, 32, rgba_png(96, 96, rgba_pixels(96, 96, 8))),
        (110, 128, 128, 32, rgba_png(128, 128, rgba_pixels(128, 128, 9))),
        (111, 192, 192, 32, rgba_png(192, 192, rgba_pixels(192, 192, 10))),
    ]
    def write_ico(name, selected):
        header = struct.pack("<HHH", 0, 1, len(selected))
        offset = 6 + len(selected) * 16
        entries = []
        payload = bytearray()
        for _, width, height, bits, data in selected:
            entries.append(struct.pack("<BBBBHHII", 0 if width >= 256 else width, 0 if height >= 256 else height,
                                       0, 0, 1, bits, len(data), offset))
            payload += data
            offset += len(data)
        (directory / name).write_bytes(header + b"".join(entries) + payload)
    write_ico("authored.ico", images)
    write_ico("largest.ico", [images[4]])
    (directory / "authored-icons.rc").write_text('1 ICON "authored.ico"\n')
    (directory / "largest-icons.rc").write_text('1 ICON "largest.ico"\n')


def pe_resources(path):
    data = Path(path).read_bytes()
    pe = struct.unpack_from("<I", data, 0x3c)[0]
    section_count = struct.unpack_from("<H", data, pe + 6)[0]
    optional_size = struct.unpack_from("<H", data, pe + 20)[0]
    optional = pe + 24
    magic = struct.unpack_from("<H", data, optional)[0]
    resource_rva = struct.unpack_from("<I", data, optional + (112 if magic == 0x10b else 128))[0]
    sections = optional + optional_size

    def file_offset(rva):
        for index in range(section_count):
            at = sections + index * 40
            virtual_size, virtual_address, raw_size, raw = struct.unpack_from("<IIII", data, at + 8)
            if virtual_address <= rva < virtual_address + max(virtual_size, raw_size):
                return raw + rva - virtual_address
        raise AssertionError(f"unmapped RVA {rva:x}")

    root = file_offset(resource_rva)
    found = {}

    def walk(relative, keys):
        at = root + relative
        named, ids = struct.unpack_from("<HH", data, at + 12)
        for index in range(named + ids):
            name, target = struct.unpack_from("<II", data, at + 16 + index * 8)
            assert not name & 0x80000000, "fixture/output unexpectedly uses named icon resources"
            key = name & 0xffff
            if target & 0x80000000:
                walk(target & 0x7fffffff, keys + [key])
            else:
                payload_rva, size = struct.unpack_from("<II", data, root + target)
                found[tuple(keys + [key])] = data[file_offset(payload_rva):file_offset(payload_rva) + size]
    if resource_rva:
        walk(0, [])
    return found


def decode_png(data):
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    at = 8
    compressed = bytearray()
    palette = []
    transparency = b""
    while at < len(data):
        size = struct.unpack_from(">I", data, at)[0]
        kind, payload = data[at + 4:at + 8], data[at + 8:at + 8 + size]
        at += size + 12
        if kind == b"IHDR":
            width, height, depth, color_type, _, _, interlace = struct.unpack(">IIBBBBB", payload)
            assert interlace == 0
        elif kind == b"PLTE":
            palette = [tuple(payload[i:i + 3]) for i in range(0, len(payload), 3)]
        elif kind == b"tRNS":
            transparency = payload
        elif kind == b"IDAT":
            compressed += payload
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color_type]
    row_bytes = (width * channels * depth + 7) // 8
    raw = zlib.decompress(compressed)
    rows = []
    prior = bytes(row_bytes)
    position = 0
    bpp = max(1, (channels * depth + 7) // 8)
    for _ in range(height):
        filter_type = raw[position]
        encoded = raw[position + 1:position + 1 + row_bytes]
        position += row_bytes + 1
        row = bytearray(row_bytes)
        for x, value in enumerate(encoded):
            left = row[x - bpp] if x >= bpp else 0
            up = prior[x]
            upper_left = prior[x - bpp] if x >= bpp else 0
            if filter_type == 0:
                predictor = 0
            elif filter_type == 1:
                predictor = left
            elif filter_type == 2:
                predictor = up
            elif filter_type == 3:
                predictor = (left + up) // 2
            else:
                p = left + up - upper_left
                choices = (abs(p - left), abs(p - up), abs(p - upper_left))
                predictor = (left, up, upper_left)[choices.index(min(choices))]
            row[x] = (value + predictor) & 255
        rows.append(bytes(row))
        prior = row
    pixels = bytearray()
    for row in rows:
        samples = []
        if depth == 8:
            samples = list(row)
        else:
            mask = (1 << depth) - 1
            for x in range(width * channels):
                bit = x * depth
                samples.append((row[bit // 8] >> (8 - depth - bit % 8)) & mask)
        for x in range(width):
            values = samples[x * channels:(x + 1) * channels]
            if color_type == 6:
                red, green, blue, alpha = values
            elif color_type == 3:
                red, green, blue = palette[values[0]]
                alpha = transparency[values[0]] if values[0] < len(transparency) else 255
            elif color_type == 2:
                red, green, blue = values; alpha = 255
            elif color_type == 4:
                red = green = blue = values[0]; alpha = values[1]
            else:
                maximum = (1 << depth) - 1
                red = green = blue = values[0] * 255 // maximum; alpha = 255
            pixels += bytes((blue, green, red, alpha))
    return width, height, bytes(pixels)


def decode_icon(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return decode_png(data)
    header, width, doubled_height, planes, depth = struct.unpack_from("<IiiHH", data)
    assert header == 40 and planes == 1 and depth == 32 and doubled_height > 0
    height = doubled_height // 2
    pixels = bytearray()
    for y in reversed(range(height)):
        start = 40 + y * width * 4
        pixels += data[start:start + width * 4]
    return width, height, bytes(pixels)


def group_entries(blob):
    reserved, kind, count = struct.unpack_from("<HHH", blob)
    assert (reserved, kind) == (0, 1) and len(blob) == 6 + count * 14
    return [struct.unpack_from("<BBBBHHIH", blob, 6 + index * 14) for index in range(count)]


def icon_set(path):
    resources = pe_resources(path)
    groups = [(key, value) for key, value in resources.items() if key[0] == 14]
    icons = {key[1]: value for key, value in resources.items() if key[0] == 3}
    return groups, icons


def verify(authored, launcher, fallback, removed):
    source_groups, source_icons = icon_set(authored)
    assert len(source_groups) == 1
    authored_by_dimension = {}
    authored_quality = {}
    for entry in group_entries(source_groups[0][1]):
        width, height, pixels = decode_icon(source_icons[entry[-1]])
        if width == height and width <= 256 and entry[5] > authored_quality.get(width, -1):
            authored_by_dimension[width] = pixels
            authored_quality[width] = entry[5]

    groups, icons = icon_set(launcher)
    assert len(groups) == 1
    entries = group_entries(groups[0][1])
    dimensions = [256 if entry[0] == 0 else entry[0] for entry in entries]
    ids = [entry[-1] for entry in entries]
    assert dimensions == [16, 32, 48]
    assert len(dimensions) == len(set(dimensions)) and ids == [1, 2, 3]
    assert sorted(icons) == ids
    for dimension, resource_id in zip(dimensions, ids):
        width, height, pixels = decode_png(icons[resource_id])
        assert (width, height) == (dimension, dimension)
        assert pixels == authored_by_dimension[dimension]
    # Hidden RGB in a transparent authored pixel is not discarded by an
    # optimizer candidate that treats it as visually irrelevant.
    assert decode_png(icons[1])[2][:4] == authored_by_dimension[16][:4]

    fallback_groups, fallback_icons = icon_set(fallback)
    assert len(fallback_groups) == 1 and len(fallback_icons) >= 1
    removed_groups, removed_icons = icon_set(removed)
    assert removed_groups == [] and removed_icons == {}
    print("PASS conventional multi-image icons, fidelity, fallback, and removal")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--generate", type=Path)
    parser.add_argument("--authored", type=Path)
    parser.add_argument("--launcher", type=Path)
    parser.add_argument("--fallback", type=Path)
    parser.add_argument("--removed", type=Path)
    args = parser.parse_args()
    if args.generate:
        generate(args.generate)
    else:
        verify(args.authored, args.launcher, args.fallback, args.removed)


if __name__ == "__main__":
    main()
