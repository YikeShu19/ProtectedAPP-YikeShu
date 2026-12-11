"""Synthetic bounds and CodeDirectory tests for inspect_macho_signature."""
import hashlib
import struct
import unittest

import inspect_macho_signature as m


def make_thin(special_slots=0, version=0x20001, team_identifier=None):
    dataoff = 0x1100
    ident = b'test\0'
    team = b'' if team_identifier is None else team_identifier + b'\0'
    header_size = 52 if version >= 0x20200 else 48 if version >= 0x20100 else 44
    team_offset = header_size + len(ident) if team else 0
    hash_offset = header_size + len(ident) + len(team) + special_slots * 32
    datasize = 128 + len(team) + special_slots * 32
    fileoff = 0x1000
    cd_length = hash_offset + 32
    super_length = 12 + 8 + cd_length
    cd = bytearray(struct.pack(
        '>9I4BI',
        m.CSMAGIC_CODEDIRECTORY, cd_length, version, 0,
        hash_offset, header_size, special_slots, 1, dataoff, 32, 2, 0, 0, 0,
    ))
    if version >= 0x20100:
        cd.extend(struct.pack('>I', 0))
    if version >= 0x20200:
        cd.extend(struct.pack('>I', team_offset))
    cd.extend(ident)
    cd.extend(team)
    cd.extend(b'\0' * (special_slots * 32))
    cd.extend(b'\0' * 32)

    header = struct.pack(
        '<IiiIIIII', 0xFEEDFACF, 0x0100000C, 0, 6, 2, 88, 0, 0
    )
    seg = bytearray(72)
    struct.pack_into('<II', seg, 0, m.LC_SEGMENT_64, 72)
    seg[8:24] = b'__LINKEDIT\0'.ljust(16, b'\0')
    struct.pack_into(
        '<QQQQ', seg, 24, 0x100000000, 0x1000,
        fileoff, dataoff + datasize - fileoff,
    )
    struct.pack_into('<IIII', seg, 56, 7, 5, 0, 0)
    cs = struct.pack('<IIII', m.LC_CODE_SIGNATURE, 16, dataoff, datasize)
    prefix = bytearray(header + seg + cs)
    prefix.extend(b'\0' * (fileoff - len(prefix)))
    prefix.extend(bytes((i % 251 for i in range(dataoff - fileoff))))

    # Build the page hash only after all covered Mach-O bytes are final.
    cd[hash_offset:hash_offset + 32] = hashlib.sha256(prefix[:dataoff]).digest()
    superblob = bytearray(struct.pack(
        '>III', m.CSMAGIC_EMBEDDED_SIGNATURE, super_length, 1
    ))
    superblob.extend(struct.pack('>II', 0, 20))
    superblob.extend(cd)
    return bytes(prefix + superblob + b'\0' * (datasize - len(superblob)))


def make_thin32(endian='<'):
    dataoff = 0x1100
    ident = b'test\0'
    header_size = 48
    hash_offset = header_size + len(ident)
    datasize = 128
    cd_length = hash_offset + 32
    super_length = 12 + 8 + cd_length
    cd = bytearray(struct.pack(
        '>9I4BI',
        m.CSMAGIC_CODEDIRECTORY, cd_length, 0x20100, 0,
        hash_offset, header_size, 0, 1, dataoff, 32, 2, 0, 0, 0,
    ))
    cd.extend(struct.pack('>I', 0))
    cd.extend(ident)
    cd.extend(b'\0' * 32)

    header = struct.pack(endian + 'IiiIIII', 0xFEEDFACE, 7, 3, 6, 2, 72, 0)
    seg = bytearray(56)
    struct.pack_into(endian + 'II', seg, 0, m.LC_SEGMENT, 56)
    seg[8:24] = b'__LINKEDIT\0'.ljust(16, b'\0')
    struct.pack_into(endian + 'IIII', seg, 24, 0x10000000, 0x1000, 0x1000, dataoff + datasize - 0x1000)
    struct.pack_into(endian + 'IIII', seg, 40, 7, 5, 0, 0)
    cs = struct.pack(endian + 'IIII', m.LC_CODE_SIGNATURE, 16, dataoff, datasize)
    prefix = bytearray(header + seg + cs)
    prefix.extend(b'\0' * (0x1000 - len(prefix)))
    prefix.extend(bytes((i % 251 for i in range(dataoff - 0x1000))))
    cd[hash_offset:hash_offset + 32] = hashlib.sha256(prefix[:dataoff]).digest()
    superblob = bytearray(struct.pack('>III', m.CSMAGIC_EMBEDDED_SIGNATURE, super_length, 1))
    superblob.extend(struct.pack('>II', 0, 20))
    superblob.extend(cd)
    return bytes(prefix + superblob + b'\0' * (datasize - len(superblob)))


def make_fat(thin, offset=0x100, cpu=0x0100000C, subtype=0, align=8, endian='>'):
    header = struct.pack(endian + 'II', 0xCAFEBABE, 1)
    arch = struct.pack(endian + 'iiIII', cpu, subtype, offset, len(thin), align)
    return header + arch + b'\0' * (offset - len(header) - len(arch)) + thin


def make_fat64(thin, offset=0x1000, cpu=0x0100000C, subtype=0, align=12, reserved=0, endian='>'):
    header = struct.pack(endian + 'II', 0xCAFEBABF, 1)
    arch = struct.pack(endian + 'iiQQII', cpu, subtype, offset, len(thin), align, reserved)
    return header + arch + b'\0' * (offset - len(header) - len(arch)) + thin


def make_overlapping_fat(thin):
    first_offset = 0x1000
    second_offset = 0x1100
    header = struct.pack('>II', 0xCAFEBABE, 2)
    first = struct.pack('>iiIII', 0x0100000C, 0, first_offset, len(thin), 8)
    second = struct.pack('>iiIII', 0x0100000C, 0, second_offset, len(thin), 8)
    data = bytearray(header + first + second)
    data.extend(b'\0' * (first_offset - len(data)))
    data.extend(thin)
    data.extend(b'\0' * (second_offset + len(thin) - len(data)))
    return bytes(data)


class InspectorTests(unittest.TestCase):
    def test_valid_and_page_hashes(self):
        result = m.inspect_file(make_thin(), verify_pages=True)
        item = result['slices'][0]
        self.assertEqual(item['code_directory']['code_page_hashes'], 'verified')
        self.assertLess(
            item['superblob']['length'], item['superblob']['reserved_size']
        )
        self.assertEqual(item['code_directory']['n_code_slots'], 1)

    def test_fat_slice(self):
        result = m.inspect_file(make_fat(make_thin()), verify_pages=True)
        self.assertEqual(result['format'], 'fat')
        self.assertEqual(len(result['slices']), 1)

    def test_fat_with_zero_architectures_is_rejected(self):
        data = struct.pack('>II', 0xCAFEBABE, 0)
        with self.assertRaisesRegex(m.FormatError, 'no architecture slices'):
            m.inspect_file(data)

    def test_fat_slice_alignment_is_enforced(self):
        data = make_fat(make_thin(), offset=0x108)
        with self.assertRaisesRegex(m.FormatError, 'declared alignment'):
            m.inspect_file(data)

    def test_fat_architecture_metadata_matches_thin_header(self):
        data = make_fat(make_thin(), cpu=0x01000007)
        with self.assertRaisesRegex(m.FormatError, 'does not match its Mach-O header'):
            m.inspect_file(data)

    def test_fat64_slice(self):
        result = m.inspect_file(make_fat64(make_thin()), verify_pages=True)
        self.assertEqual(result['format'], 'fat')
        self.assertEqual(len(result['slices']), 1)
        self.assertEqual(result['slices'][0]['fat_arch']['align'], 12)

    def test_fat64_nonzero_reserved_field_is_rejected(self):
        with self.assertRaisesRegex(m.FormatError, 'nonzero reserved field'):
            m.inspect_file(make_fat64(make_thin(), reserved=1))

    def test_fat_slices_cannot_overlap(self):
        with self.assertRaisesRegex(m.FormatError, 'slices overlap'):
            m.inspect_file(make_overlapping_fat(make_thin()))

    def test_fat_cpu_subtype_must_match_thin_header(self):
        with self.assertRaisesRegex(m.FormatError, 'does not match its Mach-O header'):
            m.inspect_file(make_fat(make_thin(), subtype=1))

    def test_thin32_little_endian_slice(self):
        result = m.inspect_file(make_thin32(), verify_pages=True)
        self.assertEqual(result['format'], 'thin')
        self.assertEqual(result['slices'][0]['cpu_type'], 7)
        self.assertEqual(result['slices'][0]['code_directory']['code_page_hashes'], 'verified')

    def test_thin32_big_endian_slice(self):
        result = m.inspect_file(make_thin32(endian='>'), verify_pages=True)
        self.assertEqual(result['format'], 'thin')
        self.assertEqual(result['slices'][0]['cpu_type'], 7)
        self.assertEqual(result['slices'][0]['code_directory']['code_page_hashes'], 'verified')

    def test_fat32_little_endian(self):
        result = m.inspect_file(make_fat(
            make_thin32(), cpu=7, subtype=3, endian='<'
        ))
        self.assertEqual(result['format'], 'fat')
        self.assertEqual(result['slices'][0]['cpu_type'], 7)

    def test_fat64_little_endian(self):
        result = m.inspect_file(make_fat64(make_thin(), endian='<'))
        self.assertEqual(result['format'], 'fat')
        self.assertEqual(result['slices'][0]['fat_arch']['align'], 12)

    def test_code_directory_rejects_noncanonical_hash_size(self):
        data = bytearray(make_thin())
        cd = 0x1100 + 20
        data[cd + 36] = 16
        with self.assertRaisesRegex(m.FormatError, 'does not match hash type 2'):
            m.inspect_file(bytes(data))

    def test_code_directory_unknown_hash_type_is_rejected(self):
        data = bytearray(make_thin())
        cd = 0x1100 + 20
        data[cd + 37] = 5
        with self.assertRaisesRegex(m.FormatError, 'unsupported CodeDirectory hash type'):
            m.inspect_file(bytes(data))

    def test_code_directory_spare2_must_be_zero(self):
        data = bytearray(make_thin())
        cd = 0x1100 + 20
        struct.pack_into('>I', data, cd + 40, 1)
        with self.assertRaisesRegex(m.FormatError, 'spare2 field must be zero'):
            m.inspect_file(bytes(data))

    def test_alternate_code_directory_is_rejected_explicitly(self):
        primary = struct.pack('>II', m.CSMAGIC_CODEDIRECTORY, 8)
        alternate = struct.pack('>II', m.CSMAGIC_CODEDIRECTORY, 8)
        first_offset = 28
        second_offset = first_offset + len(primary)
        blob = bytearray(struct.pack(
            '>III', m.CSMAGIC_EMBEDDED_SIGNATURE,
            second_offset + len(alternate), 2
        ))
        blob.extend(struct.pack('>II', 0, first_offset))
        blob.extend(struct.pack('>II', 0x1000, second_offset))
        blob.extend(primary)
        blob.extend(alternate)
        with self.assertRaisesRegex(m.FormatError, 'alternate CodeDirectory slot 4096'):
            m.parse_superblob(bytes(blob), 0, len(blob))

    def test_linkedit_vmsize_cannot_be_smaller_than_filesize(self):
        data = bytearray(make_thin())
        struct.pack_into('<Q', data, 32 + 32, 0x100)
        with self.assertRaisesRegex(m.FormatError, 'virtual size is smaller'):
            m.inspect_file(bytes(data))

    def test_code_limit64(self):
        data = bytearray(make_thin())
        dataoff = 0x1100
        old_cd_length = struct.unpack_from('>I', data, dataoff + 20 + 4)[0]
        old_cd = bytes(data[dataoff + 20:dataoff + 20 + old_cd_length])
        identifier = old_cd[44:old_cd.find(b'\0', 44) + 1]
        hash_size = old_cd[36]
        ident_offset = 64
        hash_offset = ident_offset + len(identifier)
        cd_length = hash_offset + hash_size
        cd = bytearray(struct.pack(
            '>9I4B4IQ',
            m.CSMAGIC_CODEDIRECTORY, cd_length, 0x20300, 0,
            hash_offset, ident_offset, 0, 1, 0xFFFFFFFF,
            hash_size, 2, 0, 0, 0, 0, 0, 0, dataoff,
        ))
        cd.extend(identifier)
        cd.extend(hashlib.sha256(data[:dataoff]).digest())
        super_length = 12 + 8 + cd_length
        superblob = bytearray(struct.pack(
            '>III', m.CSMAGIC_EMBEDDED_SIGNATURE, super_length, 1
        ))
        superblob.extend(struct.pack('>II', 0, 20))
        superblob.extend(cd)
        data[dataoff:dataoff + 128] = superblob + b'\0' * (128 - len(superblob))

        result = m.inspect_file(bytes(data), verify_pages=True)
        self.assertEqual(
            result['slices'][0]['code_directory']['code_limit'], dataoff
        )
        bad_spare3 = bytearray(data)
        struct.pack_into('>I', bad_spare3, dataoff + 20 + 52, 1)
        with self.assertRaisesRegex(m.FormatError, 'spare3 field must be zero'):
            m.inspect_file(bytes(bad_spare3))

    def test_code_directory_20300_requires_full_header(self):
        # Use a valid 0x20300 layout so scatterOffset and teamIDOffset are
        # present and zero; truncate only the final codeLimit64 header byte.
        data = bytearray(make_thin(version=0x20300))
        cd = 0x1100 + 20
        struct.pack_into('>I', data, cd + 4, 63)
        with self.assertRaisesRegex(m.FormatError, 'requires codeLimit64 but header is truncated'):
            m.inspect_file(bytes(data))

    def test_team_identifier_cannot_overlap_identifier(self):
        data = bytearray(make_thin(version=0x20200, team_identifier=b'TEAM'))
        # CodeDirectory starts at SuperBlob offset 20; teamIDOffset is at +48.
        struct.pack_into('>I', data, 0x1100 + 20 + 48, 54)
        with self.assertRaisesRegex(m.FormatError, 'identifier and team identifier overlap'):
            m.inspect_file(bytes(data))

    def test_special_slot_hashes_cannot_overlap_strings(self):
        data = bytearray(make_thin(special_slots=1))
        # The primary code hash begins after one 32-byte special-slot hash.
        # Move hashOffset back so the special-slot range overlaps the header.
        struct.pack_into('>I', data, 0x1100 + 20 + 16, 44 + len(b'test\0'))
        with self.assertRaisesRegex(m.FormatError, 'hash arrays overlap metadata'):
            m.inspect_file(bytes(data))

    def test_unsupported_future_code_directory_version(self):
        data = bytearray(make_thin())
        struct.pack_into('>I', data, 0x1100 + 20 + 8, 0x20400)
        with self.assertRaisesRegex(m.FormatError, 'unsupported CodeDirectory version'):
            m.inspect_file(bytes(data))

    def test_superblob_child_blobs_cannot_overlap(self):
        data = bytearray(make_thin())
        dataoff = 0x1100
        cd_length = struct.unpack_from('>I', data, dataoff + 24)[0]
        cd = bytes(data[dataoff + 20:dataoff + 20 + cd_length])
        new_cd_offset = 28
        data[dataoff + new_cd_offset:dataoff + new_cd_offset + cd_length] = cd
        struct.pack_into('>I', data, dataoff + 4, new_cd_offset + cd_length)
        struct.pack_into('>I', data, dataoff + 8, 2)
        struct.pack_into('>II', data, dataoff + 12, 0, new_cd_offset)
        struct.pack_into('>II', data, dataoff + 20, 2, 40)
        struct.pack_into('>II', data, dataoff + 40, 0xFADE0B01, 8)
        self.assertGreater(new_cd_offset + cd_length, 48)
        with self.assertRaisesRegex(m.FormatError, 'child blobs overlap'):
            m.inspect_file(bytes(data))

    def test_duplicate_superblob_slot(self):
        data = bytearray(make_thin())
        dataoff = 0x1100
        original_length = struct.unpack_from('>I', data, dataoff + 4)[0]
        primary = bytes(data[dataoff + 20:dataoff + original_length])
        second_offset = 28 + len(primary)
        data[dataoff + 28:dataoff + second_offset] = primary
        struct.pack_into('>I', data, dataoff + 8, 2)
        struct.pack_into('>I', data, dataoff + 4, second_offset + 8)
        struct.pack_into('>II', data, dataoff + 12, 0, 28)
        struct.pack_into('>II', data, dataoff + 20, 0, second_offset)
        struct.pack_into('>II', data, dataoff + second_offset, 0xFADE0B01, 8)
        with self.assertRaisesRegex(m.FormatError, 'duplicate SuperBlob slot 0'):
            m.inspect_file(bytes(data))

    def test_superblob_index_cannot_overlap_index_table(self):
        data = bytearray(make_thin())
        # The single-entry index table ends at offset 20.
        struct.pack_into('>I', data, 0x1100 + 16, 12)
        with self.assertRaisesRegex(m.FormatError, 'overlaps the index'):
            m.inspect_file(bytes(data))

    def test_bad_superblob_count(self):
        data = bytearray(make_thin())
        struct.pack_into('>I', data, 0x1108, 999)
        with self.assertRaises(m.FormatError):
            m.inspect_file(bytes(data))

    def test_bad_slot_count(self):
        data = bytearray(make_thin())
        # CodeDirectory starts after the SuperBlob header and index.
        struct.pack_into('>I', data, 0x1100 + 20 + 28, 2)
        with self.assertRaises(m.FormatError):
            m.inspect_file(bytes(data))

    def test_linkedit_does_not_cover_signature(self):
        data = bytearray(make_thin())
        # LC_SEGMENT_64 filesize is at command offset 32 + 48.
        struct.pack_into('<Q', data, 32 + 48, 0x100)
        with self.assertRaises(m.FormatError):
            m.inspect_file(bytes(data))

    def test_modified_code_page(self):
        data = bytearray(make_thin())
        data[0x1080] ^= 0x01
        # Structure-only mode parses; page-hash mode detects tampering.
        m.inspect_file(bytes(data), verify_pages=False)
        with self.assertRaisesRegex(m.FormatError, 'code page hash mismatch'):
            m.inspect_file(bytes(data), verify_pages=True)

    def test_signature_outside_file(self):
        data = bytearray(make_thin())
        struct.pack_into('<I', data, 32 + 72 + 12, 0xFFFFFF00)
        with self.assertRaises(m.FormatError):
            m.inspect_file(bytes(data))


if __name__ == '__main__':
    unittest.main(verbosity=2)
