from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import json,sys

output=Path(sys.argv[1]).resolve()
script=Path(__file__).with_name("bench.js").read_text()
page=Path('index.html')
# Extend the watchdog equally on both test copies. Report startup over 120s as a production timeout.
source=page.read_text()
assert source.count("timed out.'),120000)")==1
source=source.replace("timed out.'),120000)", "timed out.'),360000)")
page.write_text(source.replace("</script>\n</body>",script+"\n</script>\n</body>"))
class Handler(SimpleHTTPRequestHandler):
    def do_POST(self):
        if self.path!="/results":
            return self.send_error(404)
        data=json.loads(self.rfile.read(min(int(self.headers['content-length']),20000)))
        output.write_text(json.dumps(data,indent=2))
        self.send_response(204)
        self.end_headers()
ThreadingHTTPServer(('127.0.0.1',8765),Handler).serve_forever()
