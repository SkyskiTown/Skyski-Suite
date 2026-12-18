import importlib.util
import pathlib
import tempfile
import unittest
import shutil
import subprocess
s=importlib.util.spec_from_file_location("installer",pathlib.Path(__file__).resolve().parents[1]/"deploy-console.py")
m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
class InstallerTests(unittest.TestCase):
    def test_domain(self):
        self.assertEqual(m.domain_host("suite.example"),"console.suite.example")
        for v in ("console.suite.example","https://suite.example","a","a..b","bad domain","a;b"):
            with self.assertRaises(m.InstallError):m.domain_host(v)
    def test_private_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/".env"
            m.create_private(p,"original")
            self.assertEqual(p.stat().st_mode&0o777,0o600)
            with self.assertRaises(FileExistsError):m.create_private(p,"replace")
            self.assertEqual(p.read_text(),"original")
    def test_bundle(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)
            (p/m.ARCHIVE).write_bytes(b"image")
            (p/"CONSOLE-SOURCE.txt").write_text("a"*40+"\n")
            (p/"CONSOLE-IMAGE-ID.txt").write_text("sha256:"+"b"*64+"\n")
            (p/m.MANIFEST).write_text("".join(m.digest(p/n)+"  "+n+"\n" for n in m.BUNDLE_FILES))
            self.assertEqual(m.verify_bundle(p),("a"*40,"sha256:"+"b"*64))
            (p/m.ARCHIVE).write_bytes(b"changed")
            with self.assertRaises(m.InstallError):m.verify_bundle(p)
    @unittest.skipUnless(shutil.which("openssl"),"OpenSSL unavailable")
    def test_certificate_lifetime(self):
        with tempfile.TemporaryDirectory() as d:
            root=pathlib.Path(d)
            cert=root/"test.pem";key=root/"test.key"
            for days in (1,3):
                subprocess.run(["openssl","req","-x509","-nodes","-newkey","rsa:2048",
                    "-days",str(days),"-subj","/CN=console.skyski.test",
                    "-addext","subjectAltName=DNS:console.skyski.test",
                    "-keyout",str(key),"-out",str(cert)],
                    check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                if days==1:
                    # Ensure the remaining lifetime is strictly below 86400s.
                    import time
                    time.sleep(1.1)
                    with self.assertRaisesRegex(m.InstallError,"24 小时"):
                        m.validate_cert(cert,key,"console.skyski.test")
                else:
                    m.validate_cert(cert,key,"console.skyski.test")
if __name__=="__main__":unittest.main()
