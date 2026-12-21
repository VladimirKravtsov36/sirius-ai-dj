"""Loopback-only player. Serve media with byte ranges, never the sync directory."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
import re

ROOT = Path(__file__).resolve().parent
PORT = 18797


class Player(BaseHTTPRequestHandler):
    def do_HEAD(self):
        self.do_GET(head=True)

    def do_GET(self, head=False):
        if self.headers.get('Host') not in (f'127.0.0.1:{PORT}', f'localhost:{PORT}'):
            return self.send_error(403)
        name = urlsplit(self.path).path.removeprefix('/') or 'index.html'
        mime = {'index.html':'text/html; charset=utf-8','results.js':'text/javascript; charset=utf-8'}.get(name)
        if re.fullmatch(r'[A-Za-z0-9_-]+\.mp3',name):
            mime = 'audio/mpeg'
        path = ROOT/name
        if not mime or path.is_symlink() or not path.is_file():
            return self.send_error(404)
        with path.open('rb') as src:
            size = src.seek(0, 2)
            start, end = 0, size-1
            header = self.headers.get('Range','')
            match = re.fullmatch(r'bytes=(\d*)-(\d*)',header)
            if match:
                a,b = match.groups()
                if a:
                    start = int(a)
                    if b:
                        end = min(end,int(b))
                else:
                    start = max(0,size-int(b or 0))
                if start > end:
                    self.send_response(416)
                    self.send_header('Content-Range',f'bytes */{size}')
                    self.end_headers()
                    return
            self.send_response(206 if match else 200)
            self.send_header('Content-Type',mime)
            self.send_header('Accept-Ranges','bytes')
            self.send_header('Cache-Control','no-store')
            self.send_header('Cross-Origin-Resource-Policy','same-origin')
            self.send_header('X-Content-Type-Options','nosniff')
            if match:
                self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
            remaining = end-start+1
            self.send_header('Content-Length',str(remaining))
            self.end_headers()
            if head:
                return
            src.seek(start)
            try:
                while remaining:
                    chunk = src.read(min(65536,remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
            except (BrokenPipeError,ConnectionResetError):
                pass


if __name__ == '__main__':
    ThreadingHTTPServer(('127.0.0.1',PORT),Player).serve_forever()
