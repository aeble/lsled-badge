"""Transport tests: address checks run before any device is opened."""
import asyncio

import pytest

from lsled.core.i18n import LocalizedError
from lsled.drivers import DRIVERS
from lsled.transport import ble, usb


def test_usb_rejects_paths_outside_the_enumeration():
    # Auch bei eingestecktem Badge steht dieser Pfad nicht in hid.enumerate
    with pytest.raises(LocalizedError) as exc:
        asyncio.run(usb.execute("/nonexistent-hid-path", DRIVERS["lsled-usb"], []))
    assert exc.value.key == "err.usb_not_found"


def test_ble_rejects_malformed_addresses():
    with pytest.raises(LocalizedError) as exc:
        asyncio.run(ble.execute("evil", DRIVERS["lsled"], []))
    assert exc.value.key == "err.invalid_address"


@pytest.mark.parametrize("address", ["AA:BB:CC:DD:EE:FF", "12345678-1234-1234-1234-123456789ABC"])
def test_address_pattern_accepts_mac_and_uuid(address):
    assert ble.ADDRESS.fullmatch(address)


@pytest.mark.parametrize("address", ["", "AA:BB:CC:DD:EE", "AA:BB:CC:DD:EE:GG", "evil\n", "http://x"])
def test_address_pattern_rejects_everything_else(address):
    assert not ble.ADDRESS.fullmatch(address)