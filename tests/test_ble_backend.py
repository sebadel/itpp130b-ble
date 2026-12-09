import asyncio
import importlib.machinery
import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch


BACKEND_PATH = Path(__file__).parents[1] / "backend" / "ble"
loader = importlib.machinery.SourceFileLoader("ble_backend", str(BACKEND_PATH))
spec = importlib.util.spec_from_loader(loader.name, loader)
ble_backend = importlib.util.module_from_spec(spec)
loader.exec_module(ble_backend)


class FakeClient:
    def __init__(self, mtu_size, char_uuid, props):
        self.mtu_size = mtu_size
        self.services = [
            SimpleNamespace(
                characteristics=[
                    SimpleNamespace(uuid=char_uuid, properties=props),
                ]
            )
        ]
        self.writes = []

    async def write_gatt_char(self, uuid, data, response=False):
        self.writes.append((uuid, bytes(data), response))


class BleBackendTests(unittest.TestCase):
    def test_send_uses_negotiated_mtu_and_acknowledged_writes(self):
        char_uuid = "0000fff2-0000-1000-8000-00805f9b34fb"
        client = FakeClient(185, char_uuid, ["write-without-response", "write"])
        payload = b"A" * 400

        with patch.object(ble_backend.asyncio, "sleep", new=AsyncMock()):
            asyncio.run(ble_backend._send_to_printer(client, payload))

        self.assertEqual([len(chunk) for _, chunk, _ in client.writes], [182, 182, 36])
        self.assertTrue(all(resp is True for _, _, resp in client.writes))
        self.assertEqual(b"".join(chunk for _, chunk, _ in client.writes), payload)

    def test_send_falls_back_to_write_without_response_when_write_absent(self):
        char_uuid = "0000fff2-0000-1000-8000-00805f9b34fb"
        client = FakeClient(23, char_uuid, ["write-without-response"])
        payload = b"B" * 45

        with patch.object(ble_backend.asyncio, "sleep", new=AsyncMock()) as sleep_mock:
            asyncio.run(ble_backend._send_to_printer(client, payload))

        self.assertEqual([len(chunk) for _, chunk, _ in client.writes], [20, 20, 5])
        self.assertTrue(all(resp is False for _, _, resp in client.writes))
        self.assertGreaterEqual(sleep_mock.await_count, 3)

    def test_acquire_mtu_safe_calls_backend_acquire_mtu(self):
        acquire = AsyncMock()
        client = SimpleNamespace(_backend=SimpleNamespace(_acquire_mtu=acquire))

        asyncio.run(ble_backend._acquire_mtu_safe(client))

        acquire.assert_awaited_once()

    def test_prefer_le_bearer_invokes_busctl_with_device_path(self):
        with patch.object(ble_backend.subprocess, "run") as run_mock:
            ble_backend.prefer_le_bearer("dc:0d:30:4c:19:96")

        run_mock.assert_called_once_with(
            [
                "busctl",
                "set-property",
                "org.bluez",
                "/org/bluez/hci0/dev_DC_0D_30_4C_19_96",
                "org.bluez.Device1",
                "PreferredBearer",
                "s",
                "le",
            ],
            capture_output=True,
            timeout=3,
        )
