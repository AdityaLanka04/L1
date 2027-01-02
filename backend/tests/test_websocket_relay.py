"""Websocket delivery across several sockets per user and across backend workers.

`FakeRedis` implements the small part of redis.asyncio the relay uses, shared between
managers the way one Redis server is shared between Gunicorn workers. The same flow
runs against a real Redis server in tests/test_websocket_relay_redis.py.
"""
import asyncio
import time

import pytest

from services.websocket_manager import INSTANCE_PREFIX, ConnectionManager


class FakeBroker:
    def __init__(self):
        self.hashes = {}
        self.strings = {}
        self.subscribers = []


class FakePubSub:
    def __init__(self, broker):
        self.broker = broker
        self.queue = asyncio.Queue()
        self.channels = set()

    async def subscribe(self, channel):
        self.channels.add(channel)
        self.broker.subscribers.append(self)

    async def get_message(self, ignore_subscribe_messages=True, timeout=1.0):
        try:
            return await asyncio.wait_for(self.queue.get(), timeout)
        except asyncio.TimeoutError:
            return None

    async def aclose(self):
        if self in self.broker.subscribers:
            self.broker.subscribers.remove(self)


class FakeRedis:
    def __init__(self, broker):
        self.broker = broker

    async def ping(self):
        return True

    def pubsub(self):
        return FakePubSub(self.broker)

    async def publish(self, channel, data):
        receivers = [sub for sub in self.broker.subscribers if channel in sub.channels]
        for sub in receivers:
            sub.queue.put_nowait({"type": "message", "channel": channel, "data": data})
        return len(receivers)

    async def hincrby(self, key, field, amount):
        bucket = self.broker.hashes.setdefault(key, {})
        bucket[field] = int(bucket.get(field, 0)) + amount
        return bucket[field]

    async def hset(self, key, field, value):
        self.broker.hashes.setdefault(key, {})[field] = int(value)

    async def hdel(self, key, field):
        self.broker.hashes.get(key, {}).pop(field, None)

    async def hgetall(self, key):
        return {field: str(value) for field, value in self.broker.hashes.get(key, {}).items()}

    async def expire(self, key, seconds):
        return True

    async def set(self, key, value, ex=None):
        self.broker.strings[key] = value

    async def exists(self, key):
        return int(key in self.broker.strings)

    async def delete(self, key):
        self.broker.strings.pop(key, None)

    async def aclose(self):
        return None


class FakeSocket:
    def __init__(self, broken=False):
        self.messages = []
        self.broken = broken

    async def accept(self):
        return None

    async def send_json(self, message):
        if self.broken:
            raise RuntimeError("socket closed")
        self.messages.append(message)


def run(coro):
    return asyncio.run(coro)


async def settle(predicate, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.01)
    return False


def test_every_open_socket_for_a_user_receives_the_message():
    async def scenario():
        worker = ConnectionManager(redis_factory=lambda: None)
        web, phone = FakeSocket(), FakeSocket()
        await worker.connect(web, 7)
        await worker.connect(phone, 7)

        assert await worker.send_personal_message({"type": "battle_started"}, 7) is True
        await worker.disconnect(web, 7)
        assert await worker.send_personal_message({"type": "battle_completed"}, 7) is True

        assert [m["type"] for m in web.messages] == ["battle_started"]
        assert [m["type"] for m in phone.messages] == ["battle_started", "battle_completed"]
        assert worker.connection_count() == 1

    run(scenario())


def test_without_redis_an_absent_user_is_reported_offline():
    async def scenario():
        worker = ConnectionManager(redis_factory=lambda: None)
        assert await worker.send_personal_message({"type": "battle_challenge"}, 99) is False

    run(scenario())


def test_a_broken_socket_is_dropped_without_affecting_the_others():
    async def scenario():
        worker = ConnectionManager(redis_factory=lambda: None)
        broken, healthy = FakeSocket(broken=True), FakeSocket()
        await worker.connect(broken, 5)
        await worker.connect(healthy, 5)

        assert await worker.send_personal_message({"type": "ping"}, 5) is True
        assert worker.connection_count() == 1
        assert healthy.messages == [{"type": "ping"}]

    run(scenario())


def test_a_message_sent_on_one_worker_reaches_a_socket_on_another():
    async def scenario():
        broker = FakeBroker()
        worker_a = ConnectionManager(redis_factory=lambda: FakeRedis(broker))
        worker_b = ConnectionManager(redis_factory=lambda: FakeRedis(broker))
        socket_on_b = FakeSocket()
        other_user_on_a = FakeSocket()
        await worker_b.connect(socket_on_b, 42)
        await worker_a.connect(other_user_on_a, 1)
        assert await worker_b.wait_until_relaying()
        assert await worker_a.wait_until_relaying()

        delivered = await worker_a.send_personal_message({"type": "battle_challenge", "battle_id": 3}, 42)

        assert delivered is True
        assert await settle(lambda: socket_on_b.messages)
        assert socket_on_b.messages == [{"type": "battle_challenge", "battle_id": 3}]
        # The sending worker does not deliver its own relayed copy a second time.
        await worker_a.send_personal_message({"type": "hello"}, 1)
        await asyncio.sleep(0.1)
        assert other_user_on_a.messages == [{"type": "hello"}]

        await worker_a.close()
        await worker_b.close()

    run(scenario())


def test_presence_ignores_workers_whose_heartbeat_expired():
    async def scenario():
        broker = FakeBroker()
        sender = ConnectionManager(redis_factory=lambda: FakeRedis(broker))
        crashed = ConnectionManager(redis_factory=lambda: FakeRedis(broker))
        await crashed.connect(FakeSocket(), 42)
        assert await crashed.wait_until_relaying()
        # Simulate a worker that died without cleaning up: its heartbeat key expires.
        await crashed.close()
        broker.strings.pop(f"{INSTANCE_PREFIX}{crashed.instance_id}", None)

        assert await sender.send_personal_message({"type": "battle_challenge"}, 42) is False
        await sender.close()

    run(scenario())


def test_disconnect_on_the_last_socket_clears_presence():
    async def scenario():
        broker = FakeBroker()
        sender = ConnectionManager(redis_factory=lambda: FakeRedis(broker))
        worker = ConnectionManager(redis_factory=lambda: FakeRedis(broker))
        socket = FakeSocket()
        await worker.connect(socket, 8)
        assert await worker.wait_until_relaying()
        assert await sender.send_personal_message({"type": "a"}, 8) is True

        await worker.disconnect(socket, 8)

        assert await sender.send_personal_message({"type": "b"}, 8) is False
        await worker.close()
        await sender.close()

    run(scenario())


def test_redis_outage_falls_back_to_local_delivery():
    class DownRedis(FakeRedis):
        async def ping(self):
            raise ConnectionError("redis down")

    async def scenario():
        worker = ConnectionManager(redis_factory=lambda: DownRedis(FakeBroker()))
        socket = FakeSocket()
        await worker.connect(socket, 3)
        assert await worker.send_personal_message({"type": "x"}, 3) is True
        assert socket.messages == [{"type": "x"}]
        await worker.close()

    run(scenario())


@pytest.mark.parametrize("value", ["0", "false", "no"])
def test_relay_can_be_switched_off(monkeypatch, value):
    from services import websocket_manager

    monkeypatch.setenv("REDIS_URL", "redis://example.invalid:6379/0")
    monkeypatch.setenv("WEBSOCKET_REDIS_ENABLED", value)
    assert websocket_manager._default_redis_factory() is None
