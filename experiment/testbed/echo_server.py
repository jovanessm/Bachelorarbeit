"""Dummy server for the step 2 generator check: answers every request immediately with ok."""

import argparse
import asyncio

from common.protocol import Response, decode_request, encode


async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    async for line in reader:
        request = decode_request(line)
        writer.write(encode(Response(request.id, request.attempt, "ok")))
    writer.close()


async def serve(host: str, port: int) -> None:
    server = await asyncio.start_server(handle, host, port, backlog=1024)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9000)
    args = parser.parse_args()
    asyncio.run(serve(args.host, args.port))
