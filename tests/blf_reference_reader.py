"""Independent BLF reader used only by the tests.

It does NOT use python-can (which the converter uses to write the file), so a
bug in python-can's writer/reader pair cannot hide itself. It decodes the BLF
container format directly with struct + zlib, from the Vector BLF object layout.

read_blf(path) -> (start_systemtime, [dict(...), ...])
Each frame dict: t_ns (relative to file start), bus (BLF channel number as stored,
CAN 1 = 1), id, ext, remote, error, fd, brs, esi, tx, dlc, data.
"""
import struct
import zlib

LOBJ = b"LOBJ"
_FILE_HDR = struct.Struct("<4sL")
_BASE = struct.Struct("<4sHHLL")          # sig, header size, header version, obj size, obj type
_V1 = struct.Struct("<LHHQ")              # flags, client index, obj version, timestamp
_V2 = struct.Struct("<LBxHQ8x")           # flags, ts status, obj version, timestamp, orig ts
_CONTAINER = struct.Struct("<H6xL4x")     # compression, uncompressed size
_CAN = struct.Struct("<HBBL8s")           # channel, flags, dlc, id, data
_FD64 = struct.Struct("<BBBBLLLLLLLHBBL")
_ERR_EXT = struct.Struct("<HHLBBBxLLH2x8s")
_CAN_FD = struct.Struct("<HBBLLBBB5x64s")
_TS_FACTOR = {1: 10_000, 2: 1}            # 10 us units / ns units


def _objects(buf):
    """Yield (type, header-flags, timestamp, payload) for each object in buf."""
    pos = 0
    while pos + _BASE.size <= len(buf):
        if buf[pos:pos + 4] != LOBJ:
            nxt = buf.find(LOBJ, pos + 1)          # resync after padding
            if nxt < 0:
                return
            pos = nxt
            continue
        sig, hsize, hver, osize, otype = _BASE.unpack_from(buf, pos)
        if osize < hsize or pos + osize > len(buf):
            return                                  # truncated object
        if hver == 1:
            flags, _, _, ts = _V1.unpack_from(buf, pos + _BASE.size)
        elif hver == 2:
            flags, _, _, ts = _V2.unpack_from(buf, pos + _BASE.size)
        else:
            raise ValueError(f"unknown object header version {hver}")
        yield otype, flags, ts, buf[pos + hsize:pos + osize]
        pos += osize + (osize % 4)                  # objects are 4-byte padded


def read_blf(path):
    raw = open(path, "rb").read()
    sig, hdr_size = _FILE_HDR.unpack_from(raw, 0)
    if sig != b"LOGG":
        raise ValueError("not a BLF file")
    start = struct.unpack_from("<8H", raw, 56)      # SYSTEMTIME of first object
    # outer level: containers (or, rarely, plain objects)
    inner = bytearray()
    for otype, _, _, payload in _objects(raw[hdr_size:]):
        if otype == 10:
            method, usize = _CONTAINER.unpack_from(payload, 0)
            body = payload[_CONTAINER.size:]
            inner += zlib.decompress(body) if method == 2 else body
        else:
            raise ValueError(f"unexpected top-level object type {otype}")
    frames = []
    for otype, flags, ts, p in _objects(bytes(inner)):
        t_ns = ts * _TS_FACTOR.get(flags, 1)
        if otype in (1, 86):                        # CAN_MESSAGE / CAN_MESSAGE2
            ch, fl, dlc, aid, data = _CAN.unpack_from(p, 0)
            frames.append(dict(t_ns=t_ns, bus=ch, id=aid & 0x1FFFFFFF,
                               ext=bool(aid & 0x80000000), remote=bool(fl & 0x80),
                               error=False, fd=False, brs=False, esi=False,
                               tx=bool(fl & 0x1), dlc=dlc,
                               data=b"" if fl & 0x80 else data[:min(dlc, 8)]))
        elif otype == 101:                          # CAN_FD_MESSAGE_64
            (ch, dlc, valid, _, aid, _, fdf, _, _, _, _, _, direction, _, _
             ) = _FD64.unpack_from(p, 0)
            data = p[_FD64.size:_FD64.size + valid]
            frames.append(dict(t_ns=t_ns, bus=ch, id=aid & 0x1FFFFFFF,
                               ext=bool(aid & 0x80000000), remote=bool(fdf & 0x10),
                               error=False, fd=bool(fdf & 0x1000),
                               brs=bool(fdf & 0x2000), esi=bool(fdf & 0x4000),
                               tx=direction == 1, dlc=dlc, data=data))
        elif otype == 100:                          # CAN_FD_MESSAGE
            ch, fl, dlc, aid, _, _, fdf, valid, data = _CAN_FD.unpack_from(p, 0)
            frames.append(dict(t_ns=t_ns, bus=ch, id=aid & 0x1FFFFFFF,
                               ext=bool(aid & 0x80000000), remote=bool(fl & 0x80),
                               error=False, fd=bool(fdf & 1), brs=bool(fdf & 2),
                               esi=bool(fdf & 4), tx=bool(fl & 1), dlc=dlc,
                               data=data[:valid]))
        elif otype == 73:                           # CAN_ERROR_EXT
            ch = _ERR_EXT.unpack_from(p, 0)[0]
            frames.append(dict(t_ns=t_ns, bus=ch, id=0, ext=False, remote=False,
                               error=True, fd=False, brs=False, esi=False,
                               tx=False, dlc=0, data=b""))
        # other object types (markers, statistics) are ignored
    return start, frames
