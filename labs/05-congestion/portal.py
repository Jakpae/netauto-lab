from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class PortalHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        # 로그인 상태를 나타내는 빈 204 응답을 보낸다.
        if self.path == "/generate_204":
            self.send_response(204)
            self.end_headers()
        else:
            self.send_error(404)


if __name__ == "__main__":
    with ThreadingHTTPServer(("10.200.0.14", 8080), PortalHandler) as server:
        server.serve_forever()
