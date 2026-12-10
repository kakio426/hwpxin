# -*- coding: utf-8 -*-
"""바뀐 항목만 갈아 끼워 zip 을 쓴다.

원본 zip 에서 내용이 그대로인 항목은 압축된 바이트(로컬 헤더 포함)를 그대로 옮기고, 바뀐 항목과 새 항목만
새로 압축한다. 그래서 손대지 않은 그림·설정 파일은 바이트 단위로 원본과 같다.
"""
import struct
import time
import zipfile
import zlib

LOCAL = b'PK\x03\x04'
CENTRAL = b'PK\x01\x02'
END = b'PK\x05\x06'
DESC = b'PK\x07\x08'


def _dos(dt):
    y, mo, d, h, mi, s = dt
    return ((h << 11) | (mi << 5) | (s // 2)), (((y - 1980) << 9) | (mo << 5) | d)


def _central(info, offset, name, flags, method, crc, csize, usize, extra=b'', made=20, need=20, ext_attr=0, dt=None):
    t, d = _dos(dt or info.date_time) if (dt or info) else (0, 0)
    return (CENTRAL + struct.pack('<HHHHHHIIIHHHHHII', made, need, flags, method, t, d, crc, csize, usize,
                                  len(name), len(extra), 0, 0, 0, ext_attr, offset) + name + extra)


def write(path, files, order, source=None, original=None):
    """files: {이름: 바이트}. source: 원본 zip 경로, original: {이름: 원본 바이트}. 바뀌지 않은 항목은 그대로 옮긴다."""
    names = ['mimetype'] if 'mimetype' in files else []
    for n in order:
        if n in files and n not in names:
            names.append(n)
    names += sorted(n for n in files if n not in names)
    src, raw = None, {}
    if source and original is not None:
        try:
            src = open(source, 'rb')
            for info in zipfile.ZipFile(source).infolist():
                raw[info.filename] = info
        except (OSError, zipfile.BadZipFile):
            src = None
    out, central, offset = [], [], 0
    try:
        for n in names:
            data = files[n]
            if isinstance(data, str):
                data = data.encode('utf-8')
            info = raw.get(n)
            same = (src is not None and info is not None and original.get(n) == data and info.file_size < 0xFFFFFFFF
                    and info.compress_size < 0xFFFFFFFF and not (n == 'mimetype' and (info.compress_type != 0 or names[0] != 'mimetype')))
            if same:
                src.seek(info.header_offset)
                head = src.read(30)
                if head[:4] != LOCAL:
                    same = False
            if same:
                fnlen, exlen = struct.unpack('<HH', head[26:30])
                body = src.read(fnlen + exlen + info.compress_size)
                chunk = head + body
                if info.flag_bits & 0x08:            # 데이터 설명자가 뒤에 붙은 항목
                    tail = src.read(16)
                    chunk += tail[:16] if tail[:4] == DESC else tail[:12]
                central.append(_central(info, offset, info.filename.encode('utf-8') if info.flag_bits & 0x800 else info.orig_filename.encode('cp437', 'replace'),
                                        info.flag_bits, info.compress_type, info.CRC, info.compress_size, info.file_size,
                                        info.extra, (info.create_system << 8) | info.create_version, info.extract_version,
                                        info.external_attr))
                out.append(chunk)
                offset += len(chunk)
                continue
            stored = n == 'mimetype'
            if stored:
                comp, method = data, 0
            else:
                c = zlib.compressobj(zlib.Z_DEFAULT_COMPRESSION, zlib.DEFLATED, -15)
                comp, method = c.compress(data) + c.flush(), 8
            crc = zlib.crc32(data) & 0xffffffff
            name = n.encode('utf-8')
            flags = 0x800 if any(ord(ch) > 127 for ch in n) else 0
            dt = (2020, 1, 1, 0, 0, 0)
            t, d = _dos(dt)
            local = LOCAL + struct.pack('<HHHHHIIIHH', 20, flags, method, t, d, crc, len(comp), len(data), len(name), 0) + name
            central.append(_central(None, offset, name, flags, method, crc, len(comp), len(data), b'', 20, 20, 0o644 << 16, dt))
            out.append(local + comp)
            offset += len(local) + len(comp)
    finally:
        if src:
            src.close()
    cd = b''.join(central)
    end = END + struct.pack('<HHHHIIH', 0, 0, len(central), len(central), len(cd), offset, 0)
    with open(path, 'wb') as f:
        for chunk in out:
            f.write(chunk)
        f.write(cd)
        f.write(end)
