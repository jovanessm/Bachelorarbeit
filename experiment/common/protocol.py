"""Messages between load generator, gateway and backend (testbed).

JSON lines over TCP: one message per line. Responses are matched to requests
by (id, attempt), so many requests can be in flight on one connection.
Deadline-dropped requests get no response.
"""

import json
from dataclasses import asdict, dataclass
from typing import Literal

Status = Literal["ok", "error"]
STATUSES = ("ok", "error")


@dataclass(frozen=True)
class Request:
    id: int
    attempt: int  # 0 = first attempt
    send_ts: float  # wall-clock seconds, shared host clock
    deadline_ts: float  # send_ts + timeout


@dataclass(frozen=True)
class Response:
    id: int
    attempt: int
    status: Status


def encode(message: Request | Response) -> bytes:
    return (json.dumps(asdict(message)) + "\n").encode()


def decode_request(line: bytes) -> Request:
    data = json.loads(line)
    if set(data) != {"id", "attempt", "send_ts", "deadline_ts"}:
        raise ValueError(f"not a request: {data}")
    return Request(**data)


def decode_response(line: bytes) -> Response:
    data = json.loads(line)
    if set(data) != {"id", "attempt", "status"} or data["status"] not in STATUSES:
        raise ValueError(f"not a response: {data}")
    return Response(**data)
