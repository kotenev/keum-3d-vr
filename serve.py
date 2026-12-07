"""Serve the local atlas and its current knowledge graph without remote services."""
import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from web_support.offline import ROOT, graph_snapshot, backlog_snapshot, verify_assets


class AtlasHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, root=ROOT, **kwargs):
        self.root = Path(root).resolve()
        super().__init__(*args, directory=str(self.root), **kwargs)

    def _graph(self, head=False, backlog=False):
        try:
            raw = backlog_snapshot(self.root) if backlog else graph_snapshot(self.root)
        except (ValueError, KeyError, OSError) as exc:
            self.send_error(409, "Graph snapshot unavailable: " + str(exc))
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        if not head:
            self.wfile.write(raw)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in {"/graph", "/graph.json"}:
            return self._graph()
        if path == "/backlog.json":
            return self._graph(backlog=True)
        if path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        super().do_GET()

    def do_HEAD(self):
        if urlsplit(self.path).path in {"/graph", "/graph.json"}:
            return self._graph(head=True)
        if urlsplit(self.path).path == "/backlog.json":
            return self._graph(head=True, backlog=True)
        super().do_HEAD()


def make_server(port=8000, root=ROOT):
    return ThreadingHTTPServer(("127.0.0.1", port), partial(AtlasHandler, root=root))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    verify_assets()
    with make_server(args.port) as server:
        print("Open http://localhost:" + str(server.server_port), flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
