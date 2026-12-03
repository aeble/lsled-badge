"""Encoder tests: known vectors for the tile, cell and record formats of both badge families."""
from datetime import datetime

from Crypto.Cipher import AES

from lsled.drivers.lsled import CHAR_UUID, LsledDriver, encode_tiles
from lsled.drivers.lsled_usb import LsledUsbDriver
from lsled.drivers.timhodson import AES_KEY, COMMAND, IMAGE_UPLOAD, TimHodsonDriver, encode_cells


def canvas(width, height, pixels=()):
    rows = [[0] * width for _ in range(height)]
    for row, col in pixels:
        rows[row][col] = 1
    return rows


def test_tiles_pad_the_last_byte():
    # 3 Spalten, eine Kachel: Bits 101 werden zu 10100000
    bitmap, tiles = encode_tiles(canvas(3, 11, [(y, 0) for y in range(11)] + [(y, 2) for y in range(11)]))
    assert tiles == 1
    assert bitmap == b"\xa0" * 11


def test_tiles_split_at_eight_columns():
    pixels = [(y, 0) for y in range(11)] + [(y, 8) for y in range(11)]
    bitmap, tiles = encode_tiles(canvas(9, 11, pixels))
    assert tiles == 2
    assert bitmap == b"\x80\x80" * 11


def test_record_header():
    driver = LsledDriver()
    record = driver.build_record([canvas(44, 11)], "static", 5, 25)
    assert record[0:4] == b"wang"
    assert record[5] == 0x40  # 25 %
    # static geht als einbildige Animation raus: (5-1) << 4 | 5
    assert record[8] == 0x45
    assert record[16:18] == b"\x00\x06"  # 44 Spalten = 6 Kacheln
    assert len(record) == 64 + 6 * 11
    now = datetime.now()
    assert record[38] == now.year % 100
    assert record[39] == now.month


def test_brightness_steps():
    driver = LsledDriver()
    for percent, byte in [(100, 0x00), (75, 0x10), (50, 0x20), (25, 0x40), (90, 0x00), (60, 0x20)]:
        assert driver.build_record([canvas(44, 11)], "static", 5, percent)[5] == byte


def test_lsled_writes_are_padded_to_16():
    writes = LsledDriver().build_writes([canvas(44, 11)], "static", 5, 25)
    assert len(writes) == 9  # 130 Bytes Record -> 144
    assert all(w.characteristic == CHAR_UUID and len(w.data) == 16 for w in writes)


def test_usb_writes_are_padded_to_64():
    writes = LsledUsbDriver().build_writes([canvas(44, 11)], "static", 5, 25)
    assert len(writes) == 3  # 130 Bytes Record -> 192
    assert all(w.characteristic == "" and len(w.data) == 64 and w.pause == 0.1 for w in writes)


def test_cells_row_and_nibble_bytes():
    # Zeile 0/Spalte 0 -> Byte 0 Bit 7; Zeile 7/Spalte 5 -> Byte 8 Bit 0;
    # Zeile 8/Spalte 0 -> Byte 1 oberes Nibble; Zeile 11/Spalte 1 -> Byte 1 unteres Nibble
    pixels = [(0, 0), (7, 5), (8, 0), (11, 1)]
    assert encode_cells(canvas(6, 12, pixels)) == bytes([0x80, 0x81, 0, 0, 0, 0, 0, 0, 0x01])


def test_cells_pad_to_full_cells():
    assert len(encode_cells(canvas(7, 12))) == 18


def test_timhodson_command_sequence():
    writes = TimHodsonDriver().build_writes([canvas(48, 12)], "static", 5, 25)
    # DATS, 5 Datenpakete (72 Bytes in 15er-Chunks), DATCP, MODE, LIGHT, SPEED
    assert len(writes) == 10
    assert writes[0].characteristic == COMMAND and writes[0].pause == 0.5
    plain = AES.new(AES_KEY, AES.MODE_ECB).decrypt(writes[0].data)
    assert plain.startswith(bytes([8]) + b"DATS" + bytes([0, 72, 0, 0]))
    assert all(w.characteristic == IMAGE_UPLOAD and len(w.data) == 16 for w in writes[1:6])
    assert not any(w.response for w in writes[1:6])
    light = AES.new(AES_KEY, AES.MODE_ECB).decrypt(writes[8].data)
    assert light.startswith(bytes([6]) + b"LIGHT" + bytes([64]))  # 25 % von 255
    speed = AES.new(AES_KEY, AES.MODE_ECB).decrypt(writes[9].data)
    assert speed.startswith(bytes([6]) + b"SPEED" + bytes([146]))  # Stufe 5 von 1-8 auf 0-255