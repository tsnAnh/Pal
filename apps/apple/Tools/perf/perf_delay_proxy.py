import asyncio
import threading
import time
from urllib.parse import urlsplit

CHUNK_BYTES = 65536
STARTUP_SECONDS = 10


class DelayProxy:
    def __init__(self, upstream_url, rtt_ms):
        parts = urlsplit(upstream_url)
        self.upstream = (parts.hostname, parts.port)
        self.scheme = parts.scheme
        self.one_way = rtt_ms / 2000
        self.loop = asyncio.new_event_loop()
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self.serve, daemon=True)  # health: allow HX012 -- standalone harness tool, no profile scope to carry
        self.port = None
        self.server = None
        self.failure = None

    @property
    def url(self):
        return f"{self.scheme}://127.0.0.1:{self.port}"

    def serve(self):
        asyncio.set_event_loop(self.loop)
        try:
            self.server = self.loop.run_until_complete(asyncio.start_server(self.connection, "127.0.0.1", 0))
            self.port = self.server.sockets[0].getsockname()[1]
        except OSError as error:
            self.failure = error
            self.ready.set()
            return
        self.ready.set()
        self.loop.run_forever()

    async def connection(self, client_reader, client_writer):
        try:
            upstream_reader, upstream_writer = await asyncio.open_connection(*self.upstream)
        except OSError:
            client_writer.close()
            return
        await asyncio.gather(
            self.relay(client_reader, upstream_writer),
            self.relay(upstream_reader, client_writer))

    async def relay(self, reader, writer):
        queue = asyncio.Queue()
        drain = asyncio.create_task(self.deliver(queue, writer))
        try:
            while chunk := await reader.read(CHUNK_BYTES):
                await queue.put((time.monotonic() + self.one_way, chunk))
        except ConnectionError:
            pass
        await queue.put(None)
        await drain

    async def deliver(self, queue, writer):
        try:
            while (item := await queue.get()) is not None:
                due, chunk = item
                await asyncio.sleep(max(0.0, due - time.monotonic()))
                writer.write(chunk)
                await writer.drain()
        except ConnectionError:
            pass
        finally:
            writer.close()

    def __enter__(self):
        self.thread.start()
        if not self.ready.wait(STARTUP_SECONDS) or self.failure:
            raise RuntimeError(f"delay proxy did not start: {self.failure}")
        return self

    async def shutdown(self):
        self.server.close()
        tasks = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def __exit__(self, *exc):
        asyncio.run_coroutine_threadsafe(self.shutdown(), self.loop).result(STARTUP_SECONDS)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(5)
