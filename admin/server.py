import http.server
import json
import library
import secrets
import socket
from pathlib import Path

key=Path('/key').read_text().strip()
assert len(key)>=16
page=Path('/panel/index.html').read_bytes()


class Panel(http.server.BaseHTTPRequestHandler):
    def reply(self,code,body=b'',mime='application/json'):
        self.send_response(code)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Referrer-Policy','no-referrer')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path=='/':
            self.reply(200,page,'text/html; charset=utf-8')
        else:
            self.reply(404)

    def do_POST(self):
        if self.path not in ('/api','/music','/upload') or not secrets.compare_digest(self.headers.get('Authorization','').encode(),('Bearer '+key).encode()):
            return self.reply(401)
        try:
            n=int(self.headers['Content-Length'])
            if self.path=='/music':
                return self.reply(200,json.dumps(library.tracks()).encode())
            if self.path=='/upload':
                self.connection.settimeout(30)
                track=library.upload(self.rfile,n,self.headers.get('X-Title',''))
                return self.reply(201,json.dumps({'id':track}).encode())
            if not 0<n<512:
                raise ValueError()
            cmd=json.loads(self.rfile.read(n))
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(1.5)
                s.connect('/control/player.sock')
                s.sendall(json.dumps(cmd).encode()+b'\n')
                data=s.makefile('rb').readline(4096)
                if json.loads(data).get('error'):
                    return self.reply(409)
        except Exception:
            return self.reply(503)
        self.reply(200,data)

    def log_message(self,*args):
        pass


http.server.ThreadingHTTPServer(('0.0.0.0',8067),Panel).serve_forever()
