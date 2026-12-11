"""Runs on a Pi Zero 2 W (or any Pi) mounted on the bridge next to the camera. Serves one JPEG per request at /still.jpg.
Needs: Raspberry Pi OS Lite, python3-picamera2. Start at boot with a systemd unit (see CAMERA_NODE.md).
Main Pi: CAMERA=http CAMERA_URL=http://stinger-cam.local:8080/still.jpg python3 stinger_run.py ..."""
import io, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from picamera2 import Picamera2

cam = Picamera2()
cam.configure(cam.create_still_configuration(main={"size": (2304, 1296)}))
cam.start(); time.sleep(1.0)

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.split("?")[0] != "/still.jpg":
            self.send_response(404); self.end_headers(); return
        buf = io.BytesIO(); cam.capture_file(buf, format="jpeg")
        self.send_response(200); self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(buf.tell())); self.end_headers(); self.wfile.write(buf.getvalue())
    def log_message(self, *a): pass

HTTPServer(("0.0.0.0", 8080), H).serve_forever()
