"""Real-time delivery to users' open websockets, across every backend worker.

Each worker keeps its own sockets, and a user may have several (tabs, phone and web).
When Redis is configured (`REDIS_URL` or `REDIS_HOST`), every message is also published
on a Redis channel so the other workers can deliver it to their sockets. Presence is
tracked per worker in Redis, with a heartbeat, so a crashed worker stops counting as
online within `INSTANCE_TTL_SECONDS`. Without Redis, delivery stays within this worker.
"""
import asyncio
import json
import logging
import os
import time
import uuid
from typing import Dict, List, Optional, Set

from fastapi import WebSocket

logger = logging.getLogger(__name__)

CHANNEL = os.getenv("WEBSOCKET_REDIS_CHANNEL", "cerbyl:ws:deliver")
PRESENCE_PREFIX = "cerbyl:ws:online:"
INSTANCE_PREFIX = "cerbyl:ws:instance:"
HEARTBEAT_SECONDS = 20
INSTANCE_TTL_SECONDS = 60
PRESENCE_TTL_SECONDS = 24 * 60 * 60
REDIS_RETRY_SECONDS = 30


def _default_redis_factory():
    if os.getenv("WEBSOCKET_REDIS_ENABLED", "true").strip().lower() in ("0", "false", "no"):
        return None
    if not (os.getenv("REDIS_URL") or os.getenv("REDIS_HOST")):
        return None
    import redis.asyncio as aioredis
    from services.ai_job_queue import get_redis_url

    return aioredis.Redis.from_url(get_redis_url(), decode_responses=True, socket_connect_timeout=2)


class ConnectionManager:

    def __init__(self, redis_factory=_default_redis_factory):
        self.active_connections: Dict[int, Set[WebSocket]] = {}
        self.instance_id = uuid.uuid4().hex
        self._redis_factory = redis_factory
        self._redis = None
        self._redis_loop = None
        self._redis_retry_at = 0.0
        self._listener: Optional[asyncio.Task] = None
        self._subscribed = asyncio.Event()
        self._stopping = False

    # -- local state -----------------------------------------------------------------------

    def connected_user_ids(self) -> List[int]:
        return list(self.active_connections.keys())

    def connection_count(self) -> int:
        return sum(len(sockets) for sockets in self.active_connections.values())

    def is_connected_locally(self, user_id: int) -> bool:
        return bool(self.active_connections.get(user_id))

    async def connect(self, websocket: WebSocket, user_id: int):
        await websocket.accept()
        self.active_connections.setdefault(user_id, set()).add(websocket)
        logger.info("User %s connected to WebSocket (%s sockets on this worker)", user_id, self.connection_count())
        await self._ensure_listener()
        await self._presence(user_id, 1)

    async def disconnect(self, websocket: WebSocket, user_id: int):
        sockets = self.active_connections.get(user_id)
        if not sockets or websocket not in sockets:
            return
        sockets.discard(websocket)
        if not sockets:
            del self.active_connections[user_id]
        logger.info("User %s disconnected from WebSocket (%s sockets on this worker)", user_id, self.connection_count())
        await self._presence(user_id, -1)

    async def _deliver_local(self, message: dict, user_id: int) -> int:
        delivered = 0
        for websocket in list(self.active_connections.get(user_id, ())):
            try:
                await websocket.send_json(message)
                delivered += 1
            except Exception as exc:
                logger.warning("Dropping a broken socket for user %s: %s", user_id, exc)
                await self.disconnect(websocket, user_id)
        return delivered

    # -- delivery --------------------------------------------------------------------------

    async def send_personal_message(self, message: dict, user_id: int) -> bool:
        """Deliver to every socket the user has open on any worker.

        Returns True when the user had at least one socket open here or on a live worker.
        """
        delivered = await self._deliver_local(message, user_id)
        redis = await self._client()
        if redis is None:
            return delivered > 0
        try:
            await redis.publish(CHANNEL, json.dumps({
                "origin": self.instance_id,
                "user_id": user_id,
                "message": message,
            }))
            online_elsewhere = await self._online_elsewhere(redis, user_id)
        except Exception as exc:
            logger.warning("WebSocket relay unavailable, delivered on this worker only: %s", exc)
            self._drop_redis()
            return delivered > 0
        return delivered > 0 or online_elsewhere

    async def broadcast(self, message: dict, user_ids: List[int]) -> int:
        success_count = 0
        for user_id in user_ids:
            if await self.send_personal_message(message, user_id):
                success_count += 1
        return success_count

    # -- Redis relay -----------------------------------------------------------------------

    def _drop_redis(self):
        self._redis = None
        self._redis_loop = None
        self._redis_retry_at = time.monotonic() + REDIS_RETRY_SECONDS

    async def _client(self):
        loop = asyncio.get_running_loop()
        if self._redis is not None and self._redis_loop is loop:
            return self._redis
        if time.monotonic() < self._redis_retry_at:
            return None
        try:
            client = self._redis_factory()
            if client is None:
                self._redis_retry_at = float("inf")
                return None
            await client.ping()
        except Exception as exc:
            logger.warning("WebSocket relay could not reach Redis: %s", exc)
            self._drop_redis()
            return None
        self._redis, self._redis_loop = client, loop
        return client

    async def _presence(self, user_id: int, delta: int):
        redis = await self._client()
        if redis is None:
            return
        key = f"{PRESENCE_PREFIX}{user_id}"
        try:
            count = await redis.hincrby(key, self.instance_id, delta)
            if count <= 0:
                await redis.hdel(key, self.instance_id)
            await redis.expire(key, PRESENCE_TTL_SECONDS)
        except Exception as exc:
            logger.warning("Could not update WebSocket presence: %s", exc)
            self._drop_redis()

    async def _online_elsewhere(self, redis, user_id: int) -> bool:
        counts = await redis.hgetall(f"{PRESENCE_PREFIX}{user_id}")
        for instance, count in counts.items():
            if instance == self.instance_id or int(count or 0) <= 0:
                continue
            if await redis.exists(f"{INSTANCE_PREFIX}{instance}"):
                return True
        return False

    async def _ensure_listener(self):
        loop = asyncio.get_running_loop()
        if self._listener and not self._listener.done() and self._listener.get_loop() is loop:
            return
        if await self._client() is None:
            return
        self._subscribed = asyncio.Event()
        self._stopping = False
        self._listener = loop.create_task(self._listen(), name="websocket-relay")

    async def _republish_presence(self, redis):
        await redis.set(f"{INSTANCE_PREFIX}{self.instance_id}", "1", ex=INSTANCE_TTL_SECONDS)
        for user_id, sockets in list(self.active_connections.items()):
            if sockets:
                key = f"{PRESENCE_PREFIX}{user_id}"
                await redis.hset(key, self.instance_id, len(sockets))
                await redis.expire(key, PRESENCE_TTL_SECONDS)

    async def _handle_remote(self, raw):
        try:
            envelope = json.loads(raw)
            if envelope.get("origin") == self.instance_id:
                return
            user_id = int(envelope["user_id"])
            message = envelope["message"]
        except (TypeError, ValueError, KeyError) as exc:
            logger.warning("Ignoring a malformed WebSocket relay message: %s", exc)
            return
        if self.is_connected_locally(user_id):
            await self._deliver_local(message, user_id)

    async def _listen(self):
        # Python 3.11's wait_for can swallow a cancel that lands as a message arrives,
        # so the loops also check a stop flag. get_message returns within a second.
        while not self._stopping:
            redis = await self._client()
            if redis is None:
                await asyncio.sleep(5)
                continue
            pubsub = redis.pubsub()
            try:
                await pubsub.subscribe(CHANNEL)
                # Redis may have restarted and lost presence, so publish it again on every subscribe.
                await self._republish_presence(redis)
                self._subscribed.set()
                next_heartbeat = time.monotonic() + HEARTBEAT_SECONDS
                while not self._stopping:
                    if time.monotonic() >= next_heartbeat:
                        await redis.set(f"{INSTANCE_PREFIX}{self.instance_id}", "1", ex=INSTANCE_TTL_SECONDS)
                        next_heartbeat = time.monotonic() + HEARTBEAT_SECONDS
                    message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                    if message and message.get("type") == "message":
                        await self._handle_remote(message.get("data"))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("WebSocket relay listener lost Redis, retrying: %s", exc)
                self._subscribed.clear()
                self._drop_redis()
                await asyncio.sleep(2)
            finally:
                close = getattr(pubsub, "aclose", None) or getattr(pubsub, "close", None)
                try:
                    if close:
                        await close()
                except Exception:
                    pass

    async def wait_until_relaying(self, timeout: float = 5.0) -> bool:
        """For tests and health checks: wait until this worker receives relayed messages."""
        try:
            await asyncio.wait_for(self._subscribed.wait(), timeout)
            return True
        except asyncio.TimeoutError:
            return False

    async def close(self):
        self._stopping = True
        listener = self._listener
        if listener and not listener.done():
            listener.cancel()
            await asyncio.wait({listener}, timeout=3)
        redis = self._redis
        if redis is not None:
            try:
                await redis.delete(f"{INSTANCE_PREFIX}{self.instance_id}")
            except Exception:
                pass
            close = getattr(redis, "aclose", None) or getattr(redis, "close", None)
            try:
                if close:
                    await close()
            except Exception:
                pass
        self._redis = None
        self._redis_loop = None


manager = ConnectionManager()


async def notify_battle_challenge(opponent_id: int, battle_data: dict):
    message = {
        "type": "battle_challenge",
        "battle": battle_data
    }
    success = await manager.send_personal_message(message, opponent_id)
    logger.info("Battle challenge notification for user %s delivered: %s", opponent_id, success)
    return success


async def notify_battle_accepted(challenger_id: int, battle_id: int, accepter_name: str = "Your opponent"):
    message = {
        "type": "battle_accepted",
        "battle_id": battle_id,
        "opponent_name": accepter_name
    }
    await manager.send_personal_message(message, challenger_id)


async def notify_battle_declined(challenger_id: int, battle_id: int, decliner_name: str = "Your opponent"):
    message = {
        "type": "battle_declined",
        "battle_id": battle_id,
        "opponent_name": decliner_name
    }
    await manager.send_personal_message(message, challenger_id)


async def notify_battle_started(user_ids: List[int], battle_id: int):
    message = {
        "type": "battle_started",
        "battle_id": battle_id
    }
    sent_count = await manager.broadcast(message, user_ids)
    logger.info("Battle started notification reached %s/%s users", sent_count, len(user_ids))


async def notify_battle_completed(user_ids: List[int], battle_id: int, winner_id: int = None):
    message = {
        "type": "battle_completed",
        "battle_id": battle_id,
        "winner_id": winner_id
    }
    sent_count = await manager.broadcast(message, user_ids)
    logger.info("Battle completed notification reached %s/%s users", sent_count, len(user_ids))
