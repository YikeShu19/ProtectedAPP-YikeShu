#!/usr/bin/env python3
"""Read-only structural inspector for thin and universal Mach-O signatures.

Checks Mach-O load-command bounds, __LINKEDIT coverage, SuperBlob structure,
and primary CodeDirectory layout. Optional code-page verification recomputes
stored page hashes. This does not authenticate a signer or prove trust.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

LC_SEGMENT = 0x1
LC_SEGMENT_64 = 0x19
LC_CODE_SIGNATURE = 0x1D
FAT_MAGICS = {
    b'\xca\xfe\xba\xbe': ('>', False),
    b'\xbe\xba\xfe\xca': ('<', False),
    b'\xca\xfe\xba\xbf': ('>', True),
    b'\xbf\xba\xfe\xca': ('<', True),
}
THIN_MAGICS = {
    b'\xfe\xed\xfa\xce': ('>', False),
    b'\xce\xfa\xed\xfe': ('<', False),
    b'\xfe\xed\xfa\xcf': ('>', True),
    b'\xcf\xfa\xed\xfe': ('<', True),
}
CSMAGIC_EMBEDDED_SIGNATURE = 0xFADE0CC0
CSMAGIC_CODEDIRECTORY = 0xFADE0C02
HASHES = {
    1: ('sha1', 20),
    2: ('sha256', 32),
    3: ('sha256', 20),
    4: ('sha384', 48),
}


class FormatError(ValueError):
    """The input is malformed or uses a structure this prototype cannot verify."""


def need(data: bytes, offset: int, size: int, what: str) -> None:
    if offset < 0 or size < 0 or offset + size > len(data):
        raise FormatError(
            f'{what} is outside the file '
            f'(offset={offset}, size={size}, file={len(data)})'
        )


def u32(data: bytes, offset: int, endian: str, what: str) -> int:
    need(data, offset, 4, what)
    return struct.unpack_from(endian + 'I', data, offset)[0]


def parse_fat(data: bytes):
    magic = data[:4]
    if magic not in FAT_MAGICS:
        return None
    endian, is64 = FAT_MAGICS[magic]
    count = u32(data, 4, endian, 'fat_arch count')
    if count == 0:
        raise FormatError('fat binary contains no architecture slices')
    entry_size = 32 if is64 else 20
    need(data, 8, count * entry_size, 'fat_arch table')
    slices = []
    table_end = 8 + count * entry_size
    for i in range(count):
        pos = 8 + i * entry_size
        if is64:
            cpu, subtype, off, size, align, reserved = struct.unpack_from(
                endian + 'iiQQII', data, pos
            )
            if reserved != 0:
                raise FormatError(f'fat slice {i} has a nonzero reserved field')
        else:
            cpu, subtype, off, size, align = struct.unpack_from(
                endian + 'iiIII', data, pos
            )
        need(data, off, size, f'fat slice {i}')
        if off < table_end:
            raise FormatError(f'fat slice {i} overlaps the fat_arch table')
        if align >= 64 or off % (1 << align) != 0:
            raise FormatError(f'fat slice {i} does not satisfy its declared alignment')
        slices.append((cpu, subtype, off, size, align))
    ordered = sorted(
        (off, off + size) for _cpu, _sub, off, size, _align in slices
    )
    if any(ordered[i][1] > ordered[i + 1][0] for i in range(len(ordered) - 1)):
        raise FormatError('fat architecture slices overlap')
    return slices


def parse_thin(data: bytes, base: int = 0, slice_size: int | None = None):
    size = len(data) if slice_size is None else slice_size
    view = data[base:base + size]
    magic = view[:4]
    if magic not in THIN_MAGICS:
        raise FormatError(f'unsupported Mach-O magic {magic.hex()}')
    endian, is64 = THIN_MAGICS[magic]
    header_size = 32 if is64 else 28
    need(view, 0, header_size, 'Mach-O header')
    if is64:
        (_magic, cpu, subtype, _filetype, ncmds, sizeofcmds,
         _flags, _reserved) = struct.unpack_from(endian + 'IiiIIIII', view, 0)
    else:
        (_magic, cpu, subtype, _filetype, ncmds, sizeofcmds,
         _flags) = struct.unpack_from(endian + 'IiiIIII', view, 0)
    need(view, header_size, sizeofcmds, 'load command table')
    cursor = header_size
    commands_end = header_size + sizeofcmds
    signature = None
    linkedit = []

    for command_index in range(ncmds):
        if cursor + 8 > commands_end:
            raise FormatError('load command header exceeds sizeofcmds')
        cmd, cmdsize = struct.unpack_from(endian + 'II', view, cursor)
        if cmdsize < 8 or cursor + cmdsize > commands_end:
            raise FormatError(f'invalid load command size at command {command_index}')

        if cmd == LC_CODE_SIGNATURE:
            if cmdsize < 16:
                raise FormatError('LC_CODE_SIGNATURE is shorter than 16 bytes')
            dataoff, datasize = struct.unpack_from(endian + 'II', view, cursor + 8)
            if signature is not None:
                raise FormatError('multiple LC_CODE_SIGNATURE commands')
            signature = (dataoff, datasize)

        elif cmd == LC_SEGMENT_64 and is64:
            if cmdsize < 72:
                raise FormatError('LC_SEGMENT_64 is shorter than 72 bytes')
            name = view[cursor + 8:cursor + 24].split(b'\0', 1)[0].decode(
                'ascii', 'replace'
            )
            vmaddr, vmsize, fileoff, filesize = struct.unpack_from(
                endian + 'QQQQ', view, cursor + 24
            )
            if name == '__LINKEDIT':
                linkedit.append((fileoff, filesize, vmsize))

        elif cmd == LC_SEGMENT and not is64:
            if cmdsize < 56:
                raise FormatError('LC_SEGMENT is shorter than 56 bytes')
            name = view[cursor + 8:cursor + 24].split(b'\0', 1)[0].decode(
                'ascii', 'replace'
            )
            vmaddr, vmsize, fileoff, filesize = struct.unpack_from(
                endian + 'IIII', view, cursor + 24
            )
            if name == '__LINKEDIT':
                linkedit.append((fileoff, filesize, vmsize))
        cursor += cmdsize

    if cursor != commands_end:
        raise FormatError('load command sizes do not equal sizeofcmds')
    if signature is None:
        raise FormatError('LC_CODE_SIGNATURE not found')

    dataoff, datasize = signature
    need(view, dataoff, datasize, 'signature data')
    if not linkedit:
        raise FormatError('__LINKEDIT segment not found')
    if len(linkedit) != 1:
        raise FormatError('expected exactly one __LINKEDIT segment')

    fileoff, filesize, vmsize = linkedit[0]
    if dataoff < fileoff or dataoff + datasize > fileoff + filesize:
        raise FormatError('LC_CODE_SIGNATURE is not fully contained in __LINKEDIT')
    if fileoff + filesize > len(view):
        raise FormatError('__LINKEDIT file range exceeds Mach-O slice')
    if vmsize < filesize:
        raise FormatError('__LINKEDIT virtual size is smaller than its file size')

    return {
        'cpu_type': cpu,
        'cpu_subtype': subtype,
        'is_64': is64,
        'signature': (dataoff, datasize),
        'linkedit': (fileoff, filesize, vmsize),
        'slice_size': len(view),
        'view': view,
        'endian': endian,
    }


def parse_superblob(view: bytes, dataoff: int, datasize: int):
    blob = view[dataoff:dataoff + datasize]
    if len(blob) < 12:
        raise FormatError('SuperBlob is shorter than its header')
    magic, length, count = struct.unpack_from('>III', blob, 0)
    if magic != CSMAGIC_EMBEDDED_SIGNATURE:
        raise FormatError(f'bad SuperBlob magic 0x{magic:08x}')
    if length < 12 or length > datasize:
        raise FormatError('SuperBlob length is outside LC_CODE_SIGNATURE datasize')
    index_end = 12 + count * 8
    if index_end > length:
        raise FormatError('SuperBlob index table exceeds declared length')

    entries = []
    ranges = []
    seen_slots = set()
    code_directories = []
    for i in range(count):
        slot, offset = struct.unpack_from('>II', blob, 12 + i * 8)
        if slot in seen_slots:
            raise FormatError(f'duplicate SuperBlob slot {slot}')
        seen_slots.add(slot)
        if offset < index_end or offset + 8 > length:
            raise FormatError(f'SuperBlob entry {i} overlaps the index or is out of bounds')
        child_magic, child_length = struct.unpack_from('>II', blob, offset)
        if child_length < 8 or offset + child_length > length:
            raise FormatError(f'SuperBlob entry {i} length is out of bounds')
        ranges.append((offset, offset + child_length))
        entries.append({
            'slot': slot,
            'magic': f'0x{child_magic:08x}',
            'length': child_length,
            'offset': offset,
        })
        if child_magic == CSMAGIC_CODEDIRECTORY:
            if slot != 0:
                if 0x1000 <= slot < 0x1005:
                    raise FormatError(
                        f'alternate CodeDirectory slot {slot} is not supported by this inspector'
                    )
                raise FormatError(
                    f'CodeDirectory blob appears in unexpected SuperBlob slot {slot}'
                )
            code_directories.append(blob[offset:offset + child_length])
        elif slot == 0:
            raise FormatError('primary CodeDirectory slot does not contain a CodeDirectory')

    ordered_ranges = sorted(ranges)
    if any(ordered_ranges[i][1] > ordered_ranges[i + 1][0]
           for i in range(len(ordered_ranges) - 1)):
        raise FormatError('SuperBlob child blobs overlap')
    if len(code_directories) != 1:
        raise FormatError(
            f'expected exactly one primary CodeDirectory, found {len(code_directories)}'
        )
    return length, entries, code_directories[0]


def parse_code_directory(
    cd: bytes,
    signature_dataoff: int,
    verify_pages: bool,
    view: bytes,
):
    if len(cd) < 44:
        raise FormatError('CodeDirectory is shorter than the base header')
    (magic, length, version, flags, hash_offset, ident_offset,
     special_slots, code_slots, code_limit) = struct.unpack_from('>9I', cd, 0)
    if magic != CSMAGIC_CODEDIRECTORY or length != len(cd):
        raise FormatError('CodeDirectory magic or length is inconsistent')
    if version > 0x20300:
        raise FormatError(
            f'unsupported CodeDirectory version 0x{version:08x}; '
            'this inspector supports versions through 0x20300'
        )

    hash_size, hash_type, _platform, page_exp = struct.unpack_from('>4B', cd, 36)
    if hash_type not in HASHES:
        raise FormatError('unsupported CodeDirectory hash type')
    if hash_size != HASHES[hash_type][1]:
        raise FormatError(
            f'CodeDirectory hashSize {hash_size} does not match '
            f'hash type {hash_type} (expected {HASHES[hash_type][1]})'
        )
    spare2 = struct.unpack_from('>I', cd, 40)[0]
    if spare2 != 0:
        raise FormatError('CodeDirectory spare2 field must be zero')

    if version >= 0x20100:
        if len(cd) < 48:
            raise FormatError('CodeDirectory version requires scatterOffset but header is truncated')
        scatter_offset = struct.unpack_from('>I', cd, 44)[0]
        if scatter_offset != 0:
            raise FormatError('scatter CodeDirectories are not supported by this prototype')
    if version >= 0x20200 and len(cd) < 52:
        raise FormatError('CodeDirectory version requires teamIDOffset but header is truncated')
    if version >= 0x20300:
        if len(cd) < 64:
            raise FormatError('CodeDirectory version requires codeLimit64 but header is truncated')
        spare3 = struct.unpack_from('>I', cd, 52)[0]
        if spare3 != 0:
            raise FormatError('CodeDirectory spare3 field must be zero')
        if code_limit == 0xFFFFFFFF:
            code_limit = struct.unpack_from('>Q', cd, 56)[0]

    if code_limit > signature_dataoff:
        raise FormatError(
            f'CodeDirectory codeLimit {code_limit} extends beyond '
            f'signature dataoff {signature_dataoff}'
        )

    minimum_header = 44
    if version >= 0x20100:
        minimum_header = 48
    if version >= 0x20200:
        minimum_header = 52
    if version >= 0x20300:
        minimum_header = 64
    if ident_offset < minimum_header or ident_offset >= length:
        raise FormatError('CodeDirectory identOffset is outside the string area')

    ident_end = cd.find(b'\0', ident_offset)
    if ident_end < 0:
        raise FormatError('CodeDirectory identifier is not NUL terminated')
    ident_range = (ident_offset, ident_end + 1)
    string_end = ident_range[1]

    if version >= 0x20200:
        team_offset = struct.unpack_from('>I', cd, 48)[0]
        if team_offset:
            if team_offset < minimum_header or team_offset >= length:
                raise FormatError('CodeDirectory teamIDOffset is outside the string area')
            team_end = cd.find(b'\0', team_offset)
            if team_end < 0:
                raise FormatError('CodeDirectory team identifier is not NUL terminated')
            team_range = (team_offset, team_end + 1)
            if (ident_range[0] < team_range[1]
                    and team_range[0] < ident_range[1]):
                raise FormatError('CodeDirectory identifier and team identifier overlap')
            string_end = max(string_end, team_range[1])

    if page_exp == 0:
        expected_slots = 1 if code_limit else 0
        page_size = None
    else:
        if page_exp >= 63:
            raise FormatError('CodeDirectory pageSize exponent is unreasonable')
        page_size = 1 << page_exp
        expected_slots = (code_limit + page_size - 1) // page_size
    if code_slots != expected_slots:
        raise FormatError(f'nCodeSlots {code_slots} does not match expected {expected_slots}')

    hash_start = hash_offset - special_slots * hash_size
    hash_end = hash_offset + code_slots * hash_size
    if hash_start < string_end or hash_end > length:
        raise FormatError('CodeDirectory hash arrays overlap metadata or exceed the blob')

    result = {
        'version': f'0x{version:08x}',
        'flags': f'0x{flags:08x}',
        'identifier': cd[ident_offset:ident_end].decode('utf-8', 'replace'),
        'code_limit': code_limit,
        'n_code_slots': code_slots,
        'expected_code_slots': expected_slots,
        'page_size': page_size,
        'hash_size': hash_size,
        'hash_type': hash_type,
        'special_slots': special_slots,
    }

    if verify_pages:
        algorithm, _digest_size = HASHES[hash_type]
        page = code_limit if page_size is None else page_size
        for slot in range(code_slots):
            start = slot * page
            end = min(start + page, code_limit)
            expected = hashlib.new(algorithm, view[start:end]).digest()[:hash_size]
            stored = cd[
                hash_offset + slot * hash_size:
                hash_offset + (slot + 1) * hash_size
            ]
            if expected != stored:
                raise FormatError(f'code page hash mismatch at slot {slot}')
        result['code_page_hashes'] = 'verified'
    else:
        result['code_page_hashes'] = 'not checked'

    cd_hash = hashlib.new(HASHES[hash_type][0], cd).digest()[:20].hex()
    result['computed_cdhash'] = cd_hash
    return result


def inspect_slice(
    data: bytes,
    base: int = 0,
    size: int | None = None,
    verify_pages: bool = False,
):
    info = parse_thin(data, base, size)
    view = info['view']
    dataoff, datasize = info['signature']
    super_length, entries, cd = parse_superblob(view, dataoff, datasize)
    cd_info = parse_code_directory(cd, dataoff, verify_pages, view)
    fileoff, filesize, vmsize = info['linkedit']
    return {
        'cpu_type': info['cpu_type'],
        'cpu_subtype': info['cpu_subtype'],
        'slice_size': info['slice_size'],
        'lc_code_signature': {'dataoff': dataoff, 'datasize': datasize},
        'linkedit': {'fileoff': fileoff, 'filesize': filesize, 'vmsize': vmsize},
        'superblob': {
            'length': super_length,
            'reserved_size': datasize,
            'entries': entries,
        },
        'code_directory': cd_info,
    }


def inspect_file(data: bytes, verify_pages: bool = False):
    fat = parse_fat(data)
    if fat is None:
        return {
            'format': 'thin',
            'slices': [inspect_slice(data, verify_pages=verify_pages)],
        }
    slices = []
    for cpu, subtype, offset, size, align in fat:
        item = inspect_slice(data, offset, size, verify_pages)
        if item['cpu_type'] != cpu or item['cpu_subtype'] != subtype:
            raise FormatError(
                f'fat slice {offset} architecture metadata does not match its Mach-O header'
            )
        item['fat_arch'] = {
            'cpu_type': cpu,
            'cpu_subtype': subtype,
            'offset': offset,
            'size': size,
            'align': align,
        }
        slices.append(item)
    return {'format': 'fat', 'slices': slices}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('macho', type=Path)
    parser.add_argument(
        '--verify-code-pages',
        action='store_true',
        help='recompute CodeDirectory code-page hashes (read-only)',
    )
    args = parser.parse_args(argv)
    try:
        result = inspect_file(args.macho.read_bytes(), args.verify_code_pages)
    except (OSError, FormatError, struct.error) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
