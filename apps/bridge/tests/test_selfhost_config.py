"""Self-host identity, fail-closed configuration and migration isolation."""
import json
import tempfile
import unittest
from pathlib import Path

from bridge_api import API
from bridge_core import Bridge, Endpoint
from delivery import Delivery
from native_background import credentials_environment
from runtime_config import ConfigError, load
from owner_web import dashboard

DOMAIN = "msn.example.invalid"
PEER = "peer@example.invalid"
ACCOUNT = "bot@example.invalid"

def profile():
    return dict(enabled=True, allow_legacy_tcp=True, account=ACCOUNT,
        server_domain=DOMAIN, notification_hosts=["ns."+DOMAIN],
        notification_address="ns."+DOMAIN+":1863",
        switchboard_hosts=["sb."+DOMAIN], auth_host="login."+DOMAIN,
        auth_url="https://login."+DOMAIN+"/login2.srf", product_id="test-product",
        version="MSNP8")

ENV = {"SELFHOST_PASSWORD": "fixture-password", "SELFHOST_PRODUCT_KEY": "fixture-key"}

class SelfhostTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def config(self, raw, env=ENV):
        cfg = self.root/"config.json"
        cfg.write_text(json.dumps(raw), encoding="utf-8")
        return load(cfg, env)

    def test_valid_profile_and_secret_isolation(self):
        p = profile()
        p["version"] = "MSNP9"
        cfg = self.config({"selfhost": p})
        self.assertEqual([c.name for c in cfg.msn], ["selfhost"])
        self.assertEqual(cfg.msn[0].version, "MSNP9")
        self.assertIsNone(cfg.telegram_token)
        disabled = self.config({"selfhost": {"enabled": False}}, {})
        self.assertEqual(disabled.msn, ())
        with self.assertRaises(ConfigError):
            self.config({"selfhost": p}, {"ESCARGOT_PASSWORD": "old", "ESCARGOT_PRODUCT_KEY": "old"})
        for s in ENV.values():
            self.assertNotIn(s, repr(cfg))

    def test_private_namespace_and_legacy_conflict(self):
        for field, value in [
            ("server_domain", None), ("allow_legacy_tcp", False),
            ("notification_hosts", ["ns.other.invalid"]),
            ("switchboard_hosts", ["sb.evil-msn.example.invalid"]),
            ("auth_host", "login.other.invalid"),
            ("auth_url", "https://other.invalid/login2.srf"),
            ("auth_url", "http://login."+DOMAIN+"/login2.srf"),
            ("notification_address", "ns."+DOMAIN+":1935"),
        ]:
            with self.subTest(field=field,value=value):
                with self.assertRaises(ConfigError):
                    self.config({"selfhost": dict(profile(), **{field:value})})
        for provider in ("escargot", "crosstalk"):
            with self.assertRaisesRegex(ConfigError, "cannot run alongside"):
                self.config({"selfhost": profile(), provider: {"enabled": True}})
        cfg = self.config({"selfhost": profile(), "telegram":{"enabled":True}},
            dict(ENV, TELEGRAM_BOT_TOKEN="123:fixture"))
        self.assertEqual(cfg.telegram_token, "123:fixture")

    def test_separate_grants_queues_and_history(self):
        bridge = Bridge(self.root/"db")
        old, new = Endpoint("escargot", PEER), Endpoint("selfhost", PEER)
        bridge.register(old, "old-room", True)
        bridge.register(new, "new-room", True)
        bridge.grant("email:1", old, True)
        old_job = bridge.send_as("email:1", old, "old")
        api = API(bridge, "a"*48, "b"*48)
        request = {"platform": "selfhost", "address": PEER, "actor": "email:1"}
        self.assertEqual(api.call("/v1/im/send","gateway",dict(request, body="denied"))[0],403)
        self.assertIsNone(Delivery(bridge).claim("selfhost"))
        bridge.grant("email:1", new, True)
        status, _ = api.call("/v1/im/send","gateway",dict(request,body="new"))
        self.assertEqual(status, 202)
        job, peer, body = Delivery(bridge).claim("selfhost")
        self.assertNotEqual(old_job, job)
        self.assertEqual((peer,body), (PEER,"new"))
        with bridge.transaction() as conn:
            self.assertEqual(conn.execute("SELECT status FROM outbox WHERE id=?",(old_job,)).fetchone()[0],"pending")
        self.assertIn('value="selfhost"', dashboard(bridge,"fixture"))
        self.assertEqual(api.call("/v1/im/contacts","gateway",{"actor":"email:1"})[0],200)

    def test_private_credentials_file(self):
        path = self.root/"credentials.json"
        path.write_text(json.dumps(ENV),encoding="utf-8")
        self.assertEqual(credentials_environment({"ESCARGOT_PASSWORD":"stale","PATH":"keep"},path),
                         dict(ENV,PATH="keep"))
