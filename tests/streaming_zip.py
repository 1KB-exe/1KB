"""Helpers for producing the runtime's normalized streaming ZIP test fixtures."""


def normalize(value):
    data = bytearray(value)
    at = 0
    while data[at:at+4] == b'PK\x03\x04':
        data[at+6:at+8] = (int.from_bytes(data[at+6:at+8], 'little') | 0x800).to_bytes(2, 'little')
        data[at+10:at+14] = bytes(4)
        compressed = int.from_bytes(data[at+18:at+22], 'little')
        name = int.from_bytes(data[at+26:at+28], 'little')
        extra = int.from_bytes(data[at+28:at+30], 'little')
        at += 30 + name + extra + compressed
    while data[at:at+4] == b'PK\x01\x02':
        data[at+4:at+8] = (20).to_bytes(2, 'little') * 2
        data[at+8:at+10] = (int.from_bytes(data[at+8:at+10], 'little') | 0x800).to_bytes(2, 'little')
        data[at+12:at+16] = bytes(4)
        data[at+34:at+42] = bytes(8)
        name = int.from_bytes(data[at+28:at+30], 'little')
        extra = int.from_bytes(data[at+30:at+32], 'little')
        comment = int.from_bytes(data[at+32:at+34], 'little')
        at += 46 + name + extra + comment
    assert data[at:at+4] == b'PK\x05\x06'
    return bytes(data)
