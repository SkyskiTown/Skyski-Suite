"""Independent ASGI stream boundary checks plus packaging copy integrity."""
import importlib.util
from pathlib import Path
import json
import unittest

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/"apps/console/input_guard.py"
spec=importlib.util.spec_from_file_location("suite_input_guard",SOURCE)
guard=importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


class InputGuardTests(unittest.IsolatedAsyncioTestCase):
    def test_packaged_copies_match(self):
        self.assertEqual(SOURCE.read_bytes(),(ROOT/"apps/email/input_guard.py").read_bytes())
        self.assertEqual(SOURCE.read_bytes(),(ROOT/"apps/bridge/input_guard.py").read_bytes())

    async def exercise(self,chunks,headers=(),limit=64,method="POST"):
        received=[]
        sent=[]
        pending=[{"type":"http.request","body":chunk,"more_body":i<len(chunks)-1}
                 for i,chunk in enumerate(chunks)]
        async def receive():
            return pending.pop(0) if pending else {"type":"http.disconnect"}
        async def send(message):sent.append(message)
        async def app(scope,receive,send):
            while True:
                msg=await receive()
                if msg["type"]=="http.disconnect":break
                received.append(msg.get("body",b""))
                if not msg.get("more_body",False):break
            await send({"type":"http.response.start","status":200,"headers":[]})
            await send({"type":"http.response.body","body":b""})
        g=guard.JsonGuard(app,lambda _:limit)
        await g({"type":"http","method":method,"path":"/api/test","headers":list(headers)},receive,send)
        return sent[0]["status"],b"".join(received)

    async def test_streamed_unknown_length_and_replay(self):
        ct=[(b"content-type",b"application/json")]
        self.assertEqual(await self.exercise([b'{"x":',b'"hello"}'],ct),(200,b'{"x":"hello"}'))
        self.assertEqual(await self.exercise([b" "*40,b" "*25],ct),(413,b""))
        self.assertEqual(await self.exercise([b"{}"],ct+[(b"content-length",b"99")]),(413,b""))
        self.assertEqual(await self.exercise([b"{}"],ct+[(b"content-length",b"3")]),(400,b""))
        self.assertEqual(await self.exercise([b"{}"],ct+[(b"content-length",b"2"),(b"content-length",b"2")]),(400,b""))
        self.assertEqual(await self.exercise([b"{}"],ct+ct),(400,b""))
        self.assertEqual(await self.exercise([b""],ct),(200,b""))
        self.assertEqual(await self.exercise([b'{"x":1e999}'],ct),(400,b""))

    async def test_non_json_stream_not_modified(self):
        raw=b"\x00\xff\x80"*100
        self.assertEqual(await self.exercise([raw[:100],raw[100:]],[(b"content-type",b"application/octet-stream")]),(200,raw))
        self.assertEqual(await self.exercise([raw],[(b"content-type",b"application/json")],limit=None),(200,raw))

    def test_large_valid_unicode_and_node_limit(self):
        text="😀"*200000
        raw=json.dumps({"body":text},ensure_ascii=True).encode()
        self.assertEqual(guard.strict_json(raw),{"body":text})
        with self.assertRaises(ValueError):guard.strict_json(b"[" + b"0,"*20000+b"0]")


if __name__=="__main__":
    unittest.main()
