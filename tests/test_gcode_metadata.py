"""Run with: python3 -m unittest discover -s tests -v"""
from pathlib import Path
from io import BytesIO
import struct
import sys
import tempfile
import unittest
import zlib
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "neofab"))
from gcode_metadata import GCODE_METADATA_SCAN_BYTES, extract_gcode_metadata


STATS = (b"filament used [mm]=0.00, 8604.24, 0.00, 0.00, 0.00\n"
         b"filament used [g]=0.00, 25.66, 0.00, 0.00, 0.00\n"
         b"estimated printing time (normal mode)=55m 2s\n")

BAMBU_STATS = (b"; model printing time: 22m 40s; total estimated time: 28m 55s\n"
               b"; total filament length [mm] : 3000.00, 357.67\n"
               b"; total filament weight [g] : 9.00, 1.18\n")


def archive_data(entries, compression=zipfile.ZIP_DEFLATED):
    data = BytesIO()
    with zipfile.ZipFile(data, "w", compression=compression) as archive:
        for name, payload in entries.items():
            archive.writestr(name, payload)
    return data.getvalue()


def slice_plate(index=1, seconds="1735", weight="10.18"):
    return (f'<plate><metadata key="index" value="{index}"/>'
            f'<metadata key="prediction" value="{seconds}"/>'
            f'<metadata key="weight" value="{weight}"/>'
            '<filament id="1" used_m="3.00" used_g="9.00"/>'
            '<filament id="4" used_m="0.36" used_g="1.18"/></plate>')


def block(kind, data, compression=0, checksum=True):
    payload = zlib.compress(data) if compression == 1 else data
    header = struct.pack("<HHI", kind, compression, len(data))
    if compression:
        header += struct.pack("<I", len(payload))
    parameters = struct.pack("<HHH", 2, 16, 16) if kind == 5 else b"\0\0"
    result = header + parameters + payload
    return result + (struct.pack("<I", zlib.crc32(result)) if checksum else b"")


def binary(*blocks, checksum=True):
    return struct.pack("<4sIH", b"GCDE", 1, int(checksum)) + b"".join(blocks)


class MetadataTests(unittest.TestCase):
    def parse(self, data, suffix=".bgcode"):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ("print" + suffix)
            path.write_bytes(data)
            return extract_gcode_metadata(path)

    def assert_stats(self, metadata):
        self.assertEqual(metadata["duration_min"], 55)
        self.assertAlmostEqual(metadata["filament_m"], 8.60424)
        self.assertEqual(metadata["filament_g"], 25.66)

    def test_repository_prusa_xl_file(self):
        path = Path(__file__).resolve().parents[1] / "g-code/RAC_Boden_0.4n_0.2mm_PLA_XLIS_55m.bgcode"
        if not path.exists():
            self.skipTest("Local Prusa XL sample is not present")
        self.assert_stats(extract_gcode_metadata(path))

    def test_uncompressed_and_deflate(self):
        for compression in (0, 1):
            with self.subTest(compression=compression):
                self.assert_stats(self.parse(binary(block(4, STATS, compression))))

    def test_without_checksums(self):
        self.assert_stats(self.parse(binary(block(3, STATS, checksum=False), checksum=False)))

    def test_print_metadata_priority_and_large_thumbnail(self):
        data = binary(block(3, STATS.replace(b"55m 2s", b"99m")),
                      block(5, b"x" * (GCODE_METADATA_SCAN_BYTES + 1)),
                      block(4, STATS, 1), block(1, b"not decoded"))
        self.assert_stats(self.parse(data))

    def test_corrupt_or_truncated_binary(self):
        valid = binary(block(4, STATS, 1))
        for data in (b"GCDE", valid[:20], valid[:-1],
                     valid[:-1] + bytes([valid[-1] ^ 1]), b"not bgcode\n" + STATS):
            with self.subTest(length=len(data)):
                self.assertEqual(self.parse(data), {})

    def test_unknown_version_and_compression(self):
        self.assertEqual(self.parse(b"GCDE" + struct.pack("<IH", 2, 0)), {})
        self.assertEqual(self.parse(binary(block(4, STATS, 2))), {})

    def test_oversized_metadata(self):
        payload = b"x" * (GCODE_METADATA_SCAN_BYTES + 1) + STATS
        self.assertEqual(self.parse(binary(block(4, payload, 1))), {})

    def test_legacy_text_and_decimal_comma(self):
        for suffix in (".gcode", ".gco", ".gc"):
            self.assertEqual(self.parse(b";TIME:2620\n; filament used [mm] = 6045,38\n"
                                        b"; filament used [g] = 18,18\n", suffix),
                             {"duration_min": 44, "filament_m": 6.04538, "filament_g": 18.18})

    def test_text_multiple_tools_and_large_tail(self):
        self.assert_stats(self.parse(b"G1 X0\n" * GCODE_METADATA_SCAN_BYTES + STATS, ".gcode"))

    def test_multiple_active_tools(self):
        stats = STATS.replace(b"0.00, 8604.24", b"1000.00, 8604.24").replace(b"0.00, 25.66", b"10.00, 25.66")
        result = self.parse(binary(block(4, stats)))
        self.assertAlmostEqual(result["filament_m"], 9.60424)
        self.assertAlmostEqual(result["filament_g"], 35.66)

    def test_first_layer_is_not_total_duration(self):
        self.assertEqual(self.parse(b"; estimated first layer printing time = 4m\n"
                                    b"; estimated printing time = 55m\n", ".gcode"),
                         {"duration_min": 55})

    def test_bambu_text_uses_total_time_and_all_filaments(self):
        result = self.parse(BAMBU_STATS, ".gcode")
        self.assertEqual(result["duration_min"], 29)
        self.assertAlmostEqual(result["filament_m"], 3.35767)
        self.assertAlmostEqual(result["filament_g"], 10.18)

    def test_bambu_and_orca_3mf_headers(self):
        for suffix in (".gcode.3mf", ".3mf", ".GCODE.3MF"):
            for compression in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                with self.subTest(suffix=suffix, compression=compression):
                    data = archive_data({"Metadata/plate_1.gcode": BAMBU_STATS}, compression)
                    self.assertEqual(self.parse(data, suffix), self.parse(BAMBU_STATS, ".gcode"))

    def test_3mf_xml_totals_take_priority_without_double_counting(self):
        result = self.parse(archive_data({
            "Metadata/slice_info.config": '<config>' + slice_plate() + '</config>',
            "Metadata/plate_1.gcode": BAMBU_STATS,
            "Metadata/plate_1.png": b"not metadata",
        }), ".gcode.3mf")
        self.assertEqual(result, {"duration_min": 29, "filament_m": 3.36, "filament_g": 10.18})

    def test_3mf_multiple_plates_and_filaments(self):
        result = self.parse(archive_data({
            "Metadata/slice_info.config": '<config>' + slice_plate() + slice_plate(2) + '</config>',
        }), ".3mf")
        self.assertEqual(result, {"duration_min": 58, "filament_m": 6.72, "filament_g": 20.36})

    def test_3mf_missing_xml_values_fall_back_to_gcode(self):
        xml = '<config>' + slice_plate().replace('value="1735"', 'value="NaN"') + '</config>'
        result = self.parse(archive_data({"Metadata/slice_info.config": xml,
                                          "Metadata/plate_1.gcode": BAMBU_STATS}), ".3mf")
        self.assertEqual(result["duration_min"], 29)
        self.assertEqual(result["filament_g"], 10.18)

    def test_3mf_incomplete_plate_does_not_publish_partial_totals(self):
        result = self.parse(archive_data({"Metadata/plate_1.gcode": BAMBU_STATS,
                                          "Metadata/plate_2.gcode": b"; total estimated time: 1h\n"}), ".3mf")
        self.assertEqual(result, {"duration_min": 89})

    def test_3mf_unsliced_corrupt_and_unrelated_files(self):
        for data in (b"not zip", archive_data({"3D/3dmodel.model": STATS}),
                     archive_data({"Metadata/slice_info.config": b"<broken"}),
                     archive_data({"../plate_1.gcode": BAMBU_STATS})):
            with self.subTest(length=len(data)):
                self.assertEqual(self.parse(data, ".3mf"), {})

    def test_3mf_bad_or_oversized_xml_can_use_header(self):
        for xml in (b"<broken", b"x" * (GCODE_METADATA_SCAN_BYTES + 1),
                    b'<!DOCTYPE config [<!ENTITY x "bad">]><config>&x;</config>'):
            result = self.parse(archive_data({"Metadata/slice_info.config": xml,
                                              "Metadata/plate_1.gcode": BAMBU_STATS}), ".3mf")
            self.assertEqual(result["duration_min"], 29)

    def test_3mf_toolpath_scan_is_bounded(self):
        data = b"G1 X0\n" * GCODE_METADATA_SCAN_BYTES + BAMBU_STATS
        self.assertEqual(self.parse(archive_data({"Metadata/plate_1.gcode": data}), ".3mf"), {})


if __name__ == "__main__":
    unittest.main()
