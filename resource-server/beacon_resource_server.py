#!/usr/bin/env python3
# HTTPS update server: file manifest, game files and notices.

import argparse, os, ssl, sys, json, gzip, re, time, base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "gate"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from core import address_limits  # noqa: E402
import settings  # noqa: E402
import manifest  # noqa: E402

RES_ROOT = "."
OVERLAY_ROOT = None
MANIFEST_ONLY = False    # True when only the manifest and its descriptor are served: the game's files are put on the device by an installer
GATE_HOST = settings.PUBLIC_HOST
GATE_PORT = settings.GATE_PORT
MANIFEST_NAMES = {"update_version_md5", "update_version_md5.md5",
                  "remote_version_md5", "remote_version_md5.md5"}
_MERGED_MANIFEST_NAMES = {"update_version_md5", "remote_version_md5"}


def _manifest_bytes(fp):
    with open(fp, "rb") as f:
        raw = f.read()
    if os.path.basename(fp) not in _MERGED_MANIFEST_NAMES:
        return raw
    try:
        return manifest.merge_overlay(raw, OVERLAY_ROOT)
    except Exception as e:
        sys.stdout.write("[res]   overlay merge failed (%s) -- serving base manifest\n" % e)
        sys.stdout.flush()
        return raw

def guess_type(path):
    if path.endswith(".json") or "version_md5" in path: return "application/json"
    if path.endswith(".ab"):  return "application/octet-stream"
    if path.endswith(".usm"): return "application/octet-stream"
    return "application/octet-stream"


_INDEX_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "gate", "accounts", "index.json")
_index_cache = {"mtime": None, "accounts": {}}


def _index_uuid(account_id):
    try:
        mt = os.stat(_INDEX_PATH).st_mtime
        if mt != _index_cache["mtime"]:
            with open(_INDEX_PATH, "r", encoding="utf-8") as f:
                _index_cache["accounts"] = json.load(f).get("accounts", {})
            _index_cache["mtime"] = mt
        return int(_index_cache["accounts"][account_id]["uuid"])
    except (OSError, ValueError, KeyError, TypeError):
        return 100001

# Seconds one read or write of a request may take, the TLS handshake included.
# It is 15, the same as the game servers' pre-login silence (address_limits.PRE_LOGIN_TIMEOUT): the game answers within a moment, so a longer wait is a stuck client.
REQUEST_TIMEOUT = address_limits.PRE_LOGIN_TIMEOUT


# The update server: one thread per request, and no more than UPDATE_CONNECTIONS_PER_ADDRESS at once for one address.
class LimitedServer(ThreadingHTTPServer):
    # `address` is (host, port) to listen on, `handler` the request handler class.
    def __init__(self, address, handler) -> None:
        super().__init__(address, handler)
        self.cap = address_limits.ConnectionCap(address_limits.UPDATE_CONNECTIONS_PER_ADDRESS, settings.UNLIMITED_ADDRESSES)    # connections per address

    # Starts the request's thread, unless the address already holds its share of connections: then the connection is closed at once.
    def process_request(self, request, client_address) -> None:
        if not self.cap.enter(client_address[0]):
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    # Handles the request in its own thread and gives its place under the limit back afterwards.
    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.cap.leave(client_address[0])


# Handles one update-server request.
class H(BaseHTTPRequestHandler):
    # Seconds one read or write may take: a client that stalls is dropped (StreamRequestHandler applies it to the socket).
    timeout = REQUEST_TIMEOUT

    # Makes the TLS handshake here, in the request's own thread, with the timeout above.
    # Made in the accept loop it would let one client that never answers hold up every other request.
    # A handshake that fails ends the request quietly: scanners and plain HTTP on the TLS port do it all the time.
    def setup(self) -> None:
        super().setup()
        self.handshake_failed = False    # whether the request ends at once because the TLS handshake failed
        try:
            self.request.do_handshake()
        except (ssl.SSLError, OSError):
            self.handshake_failed = True

    # Reads and answers the requests of the connection, or nothing when the handshake failed.
    def handle(self) -> None:
        if not self.handshake_failed:
            super().handle()

    # Writes one line per request to the console and the access log.
    # `fmt` and `args` are the handler's own message, used only when the request has no path.
    # A request that cannot be parsed (a port scanner, plain HTTP on the TLS port) is logged by the base class before it sets `self.path`;
    # reading the attribute raised an AttributeError traceback on the server, so the handler's own message is used then.
    def log_message(self, fmt, *args):
        line = "[res] %s\n" % (getattr(self, "path", None) or (fmt % args))[:200]
        sys.stdout.write(line); sys.stdout.flush()
        try:
            with open("beacon_res_access.log", "a", encoding="utf-8") as f: f.write(line)
        except Exception: pass

    def _find(self, name):
        if MANIFEST_ONLY and name not in MANIFEST_NAMES:
            return None
        if OVERLAY_ROOT:
            p = os.path.join(OVERLAY_ROOT, name)
            if os.path.isfile(p):
                return p
        p = os.path.join(RES_ROOT, name)
        return p if os.path.isfile(p) else None

    def _resolve(self):
        path = self.path.split("?", 1)[0]
        base = os.path.basename(path)
        fp = self._find(base)
        if fp:
            return ("file", fp)
        m = re.match(r'^(.*\.(?:ab|awb|usm|acb|acf|mp4|bytes|bundle))\.[0-9A-Fa-f]{16,}$', base)
        if m:
            fpr = self._find(m.group(1))
            if fpr:
                return ("file", fpr)
        m2 = re.match(r'^(.*)\.[0-9A-Fa-f]{16,}$', base)
        if m2:
            real2 = m2.group(1)
            if "." in real2:
                fpr2 = self._find(real2)
                if fpr2:
                    return ("file", fpr2)
        if base.endswith(".md5"):
            fpNo = self._find(base[:-4])
            if fpNo:
                return ("md5", fpNo)
        fp2 = self._find(base + ".md5")
        if fp2:
            return ("file", fp2)
        return None

    def _send_json(self, obj):
        data = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle_verify(self):
        from urllib.parse import urlparse, parse_qs
        q = parse_qs(urlparse(self.path).query)
        account_id = (q.get("account_id", [""])[0]) or "guest"
        platform   = (q.get("platform", [""])[0])
        uuid_num = _index_uuid(account_id)
        obj = {
            "errcode": 0,
            "gatesvrs": [{"address": "%s:%d" % (GATE_HOST, GATE_PORT), "ipv6_ip": ""}],
            "login_token": "L6BMdekz6Z",
            "uuid": uuid_num,
            "is_new_role": True,
            "account_id": account_id,
        }
        sys.stdout.write("[res] AUTH platform_auth account_id=%s platform=%s -> gate %s:%d uuid=%d\n"
                         % (account_id, platform, GATE_HOST, GATE_PORT, uuid_num)); sys.stdout.flush()
        self._send_json(obj)

    def _send_tsi_envelope(self, inner_obj):
        self.protocol_version = "HTTP/1.1"
        inner_bytes = json.dumps(inner_obj, separators=(",", ":")).encode("utf-8")
        data_field = base64.b64encode(base64.b64encode(inner_bytes)).decode("ascii")
        self._send_json({"code": 1, "msg": "ok", "data": data_field})

    def do_GET(self):
        pl = self.path.split("?", 1)[0]
        # The Global client asks for the list at /live_list/ (or /staging_list/) under its own host.
        # The CN and iOS clients use /sliebiao/swt/.
        if pl in ("/sliebiao/swt/server_list.json", "/live_list/server_list.json", "/staging_list/server_list.json"):
            self_port = self.server.server_port
            sys.stdout.write("[res] server_list.json (self_port=%d)\n" % self_port); sys.stdout.flush()
            rows = [{
                "name": "Beacon",
                "IP": settings.PUBLIC_HOST,
                "WWW": "https://%s" % settings.PUBLIC_HOST,
                "port": self_port,
                "tag": 1,
            }]
            try:
                fb = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "feedback_url.txt"), "rb").read().decode("utf-8-sig").strip()
            except OSError:
                fb = ""
            if fb:
                rows.append({"name": "feedback", "tag": 0, "feedback_url": fb})
            self._send_json(rows)
            return
        if pl.startswith("/notice/"):
            m = re.match(r"^/notice/(release|debug)/([A-Za-z0-9_.-]+)$", pl)
            fn = os.path.join(os.path.dirname(os.path.abspath(__file__)), "notice", m.group(1), m.group(2)) if m else None
            if fn and not os.path.isfile(fn) and m.group(1) == "debug":
                alt = os.path.join(os.path.dirname(os.path.abspath(__file__)), "notice", "release", m.group(2))
                if os.path.isfile(alt):
                    fn = alt
            if fn and os.path.isfile(fn):
                with open(fn, "rb") as f:
                    body = f.read()
                ctype = {"json": "application/json", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg"}.get(fn.rsplit(".", 1)[-1].lower(), "application/octet-stream")
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif m and m.group(2) == "maintenance_notice.json":
                self._send_json([])
            else:
                self.send_response(404)
                self.end_headers()
            return
        if pl.startswith("/verify/platform_auth") or pl == "/verify/platform_auth":
            try: self._handle_verify()
            except Exception as e:
                sys.stdout.write("[res] AUTH ERR %s\n" % e); sys.stdout.flush()
                try: self.send_response(500); self.end_headers()
                except: pass
            return
        if pl == "/privacy/agreement.html":
            body = (
                "<!DOCTYPE html><html><head><meta charset=\"utf-8\">"
                "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
                "</head><body style=\"font-family:sans-serif;padding:16px;\">"
                "<h3>Privacy Agreement</h3><p>Black Beacon (private server revival).</p>"
                "</body></html>"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if "/api/sdk/op/v1/conf/" in pl:
            sys.stdout.write("[res] TSI-CONF %s\n" % self.path[:160]); sys.stdout.flush()
            parts = [p for p in pl.split("/") if p]
            gameid, channelid = (parts[-2], parts[-1]) if len(parts) >= 2 else ("159", "0")
            inner = {
                "ts": str(int(time.time() * 1000)),
                "apiDataUrl": "/api/sdk/op/v1/data/%s/%s" % (gameid, channelid),
                "apiSecretKey": "beacon-dummy-key",
            }
            self._send_tsi_envelope(inner)
            return
        if "/api/sdk/op/v1/data/" in pl:
            sys.stdout.write("[res] TSI-DATA %s\n" % self.path[:160]); sys.stdout.flush()
            _ios_native = (self.server.server_port == 8443)
            version_obj = {"status": True, "verCode": 230 if _ios_native else 999999}
            version_inner = version_obj if _ios_native else json.dumps(version_obj, separators=(",", ":"))
            _privacy_web_url = ("https://%s:%d/privacy/agreement.html" % (settings.PUBLIC_HOST, self.server.server_port)) if _ios_native else ""
            _api_agree = "https://%s:%d/privacy/agreement.html" % (settings.PUBLIC_HOST, self.server.server_port) if _ios_native else ""
            privacy_obj = {"status": False, "webUrl": _privacy_web_url, "apiAgree": _api_agree, "version": -1}
            privacy_inner = privacy_obj if _ios_native else json.dumps(privacy_obj, separators=(",", ":"))
            payment_obj = {"status": False}
            payment_inner = payment_obj if _ios_native else json.dumps(payment_obj, separators=(",", ":"))
            inner = {
                "payment": payment_inner,
                "version": version_inner,
                "privacyProtocol": privacy_inner,
            }
            self._send_tsi_envelope(inner)
            return
        r = self._resolve()
        if not r:
            sys.stdout.write("[res] 404 %s\n" % self.path[:120]); sys.stdout.flush()
            self.send_response(404); self.end_headers(); self.wfile.write(b"not found"); return
        kind, fp = r
        try:
            if kind == "md5":
                manifest_bytes = _manifest_bytes(fp)
                data = manifest.descriptor_bytes(manifest_bytes)
                ctype = "application/json"
            else:
                bn = os.path.basename(fp)
                data = _manifest_bytes(fp) if bn in _MERGED_MANIFEST_NAMES else open(fp, "rb").read()
                ctype = guess_type(fp)
                if bn in ("update_version_md5", "remote_version_md5") and "plain=1" in self.path:
                    ctype = "application/json"
                elif bn in ("update_version_md5", "remote_version_md5"):
                    import gzip as _gz, io as _io
                    buf = _io.BytesIO()
                    with _gz.GzipFile(fileobj=buf, mode="wb") as gz:
                        gz.write(data)
                    data = buf.getvalue()
                    ctype = "application/octet-stream"
                    sys.stdout.write("[res]   (gzipped %s -> %d bytes)\n" % (bn, len(data))); sys.stdout.flush()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except BrokenPipeError:
            pass
        except Exception as e:
            sys.stdout.write("[res] ERR %s: %s\n" % (self.path[:80], e)); sys.stdout.flush()
            try: self.send_response(500); self.end_headers()
            except: pass

def main():
    global RES_ROOT, OVERLAY_ROOT, GATE_HOST, GATE_PORT, MANIFEST_ONLY
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True, help="dir with extracted files/update contents")
    ap.add_argument("--overlay", default=None,
                    help="optional dir checked before --root; its "
                         "update_version_md5.overlay.json is merged into the manifest")
    ap.add_argument("--manifest-only", action="store_true",
                    help="serve only the manifest and its descriptor from --root (made by build_manifest.py); "
                         "game files are not served, an installer puts them on the device")
    ap.add_argument("--cert", required=True)
    ap.add_argument("--port", type=int, default=443)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--gate-host", default=GATE_HOST, help="raw-TCP gate IP returned by platform_auth")
    ap.add_argument("--gate-port", type=int, default=GATE_PORT, help="raw-TCP gate port")
    a = ap.parse_args()
    RES_ROOT = a.root
    OVERLAY_ROOT = a.overlay
    MANIFEST_ONLY = a.manifest_only
    if MANIFEST_ONLY and OVERLAY_ROOT:
        ap.error("--manifest-only serves a finished manifest, so it takes no --overlay")
    GATE_HOST = a.gate_host
    GATE_PORT = a.gate_port
    print("[res] platform_auth -> gate %s:%d" % (GATE_HOST, GATE_PORT))
    if not os.path.isdir(RES_ROOT):
        print("root not a dir:", RES_ROOT); sys.exit(1)
    n_ab = len([f for f in os.listdir(RES_ROOT) if f.endswith(".ab")])
    print("[res] serving %s (%d .ab files%s)" % (RES_ROOT, n_ab, "; manifest only" if MANIFEST_ONLY else ""))
    if OVERLAY_ROOT:
        if not os.path.isdir(OVERLAY_ROOT):
            print("overlay not a dir:", OVERLAY_ROOT); sys.exit(1)
        n_ov = len([f for f in os.listdir(OVERLAY_ROOT) if f.endswith(".ab")])
        ovm = os.path.join(OVERLAY_ROOT, "update_version_md5.overlay.json")
        n_me = len(json.load(open(ovm, encoding="utf-8-sig")).get("Versions", {})) if os.path.isfile(ovm) else 0
        print("[res] OVERLAY %s (%d .ab, %d manifest rows merged)" % (OVERLAY_ROOT, n_ov, n_me))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(a.cert)
    srv = LimitedServer((a.host, a.port), H)
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True, do_handshake_on_connect=False)
    print("[res] RESOURCE server https://%s:%d" % (a.host, a.port))
    srv.serve_forever()

if __name__ == "__main__":
    main()
