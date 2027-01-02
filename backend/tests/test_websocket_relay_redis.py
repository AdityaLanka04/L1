"""Websocket relay between two workers through a real Redis server on an isolated Unix socket.

Runs in the `redis-queue` job of .github/workflows/test-product-trust.yml and skips when
redis-server isn't installed.
"""
import asyncio
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.websocket_manager import INSTANCE_PREFIX, ConnectionManager  # noqa: E402


class Socket:
    def __init__(self):
        self.messages = []

    async def accept(self):
        return None

    async def send_json(self, message):
        self.messages.append(message)


@pytest.fixture()
def redis_socket(tmp_path):
    binary = shutil.which("redis-server") or "/opt/homebrew/bin/redis-server"
    if not Path(binary).exists():
        pytest.skip("redis-server is required for the websocket relay integration test")
    short_dir = tempfile.TemporaryDirectory(prefix="bwws-", dir="/tmp")
    socket = str(Path(short_dir.name) / "redis.sock")
    process = subprocess.Popen([
        binary, "--port", "0", "--unixsocket", socket,
        "--save", "", "--appendonly", "no", "--dir", str(tmp_path),
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(200):
            if Path(socket).exists():
                break
            time.sleep(0.02)
        else:
            pytest.fail("Isolated Redis did not start")
        yield socket
    finally:
        process.terminate()
        process.wait(timeout=5)
        short_dir.cleanup()


def test_two_workers_relay_messages_and_presence_through_redis(redis_socket):
    import redis.asyncio as aioredis

    def factory():
        return aioredis.Redis(unix_socket_path=redis_socket, decode_responses=True)

    async def scenario():
        worker_a = ConnectionManager(redis_factory=factory)
        worker_b = ConnectionManager(redis_factory=factory)
        on_b = Socket()
        await worker_b.connect(on_b, 42)
        assert await worker_b.wait_until_relaying()

        assert await worker_a.send_personal_message({"type": "battle_challenge", "battle_id": 9}, 42) is True
        for _ in range(200):
            if on_b.messages:
                break
            await asyncio.sleep(0.01)
        assert on_b.messages == [{"type": "battle_challenge", "battle_id": 9}]

        # A worker that stops heartbeating no longer counts as having the user online.
        await worker_b.close()
        probe = factory()
        assert not await probe.exists(f"{INSTANCE_PREFIX}{worker_b.instance_id}")
        await probe.aclose()
        assert await worker_a.send_personal_message({"type": "battle_started"}, 42) is False
        await worker_a.close()

    asyncio.run(scenario())
