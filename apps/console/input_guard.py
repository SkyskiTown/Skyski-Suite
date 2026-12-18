"""Bounded, strict JSON input for independently packaged Suite services.

Keep the three component copies byte-identical. This module has no third-party
dependencies; Bridge uses strict_json directly, Console/Email use JsonGuard.
"""
import json
import math


def _unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("Duplicate JSON field")
        result[key] = value
    return result


def _reject_constant(_value):
    raise ValueError("Non-finite JSON number")


def strict_json(raw, *, max_depth=32):
    """Reject ambiguous, non-finite, invalid Unicode and deeply nested JSON."""
    value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                       parse_constant=_reject_constant)
    stack = [(value, 0)]
    visited = 0
    max_nodes = 16384
    while stack:
        node, depth = stack.pop()
        visited += 1
        if visited + len(stack) > max_nodes:
            raise ValueError("Too many JSON values")
        if depth > max_depth:
            raise ValueError("JSON nesting too deep")
        if isinstance(node, (dict, list)) and visited + len(stack) + len(node) > max_nodes:
            raise ValueError("Too many JSON values")
        if isinstance(node, dict):
            for key, item in node.items():
                key.encode("utf-8", "strict")
                stack.append((item, depth + 1))
        elif isinstance(node, list):
            stack.extend((item, depth + 1) for item in node)
        elif isinstance(node, str):
            node.encode("utf-8", "strict")
        elif isinstance(node, float) and not math.isfinite(node):
            raise ValueError("Non-finite JSON number")
    return value


class JsonGuard:
    """ASGI preflight for JSON requests; streamed binary uploads bypass it."""
    def __init__(self, app, limits):
        self.app = app
        self.limits = limits

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in ("POST", "PUT", "PATCH", "DELETE"):
            return await self.app(scope, receive, send)
        limit = self.limits(scope["path"])
        if limit is None:
            return await self.app(scope, receive, send)
        headers = scope.get("headers", ())
        types = [v.split(b";", 1)[0].strip().lower() for k, v in headers if k == b"content-type"]
        if len(types) > 1:
            return await self.reject(send, 400)
        if types and types[0] != b"application/json" and not types[0].endswith(b"+json"):
            return await self.app(scope, receive, send)
        lengths = [v for k, v in headers if k == b"content-length"]
        if len(lengths) > 1 or (lengths and (not lengths[0].isdigit() or len(lengths[0]) > 12)):
            return await self.reject(send, 400)
        if lengths and int(lengths[0]) > limit:
            return await self.reject(send, 413)
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                return await self.reject(send, 400)
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > limit:
                return await self.reject(send, 413)
            body.extend(chunk)
            if not message.get("more_body", False):
                break
        if lengths and len(body) != int(lengths[0]):
            return await self.reject(send, 400)
        raw = bytes(body)
        if raw:
            try:
                strict_json(raw)
            except (ValueError, RecursionError):
                return await self.reject(send, 400)
        delivered = False

        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": raw, "more_body": False}
            return await receive()

        return await self.app(scope, replay, send)

    @staticmethod
    async def reject(send, status):
        body = b'{"detail":"Request body too large"}' if status == 413 else b'{"detail":"Invalid JSON request"}'
        await send({"type": "http.response.start", "status": status, "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
            (b"cache-control", b"no-store"),
            (b"x-content-type-options", b"nosniff"),
        ]})
        await send({"type": "http.response.body", "body": body})
