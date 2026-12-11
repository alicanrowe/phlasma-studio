"""Runs on a Pi Zero 2 W (or any Pi) mounted on the bridge next to the camera. Serves one JPEG per request at /still.jpg.
Needs: Raspberry Pi OS Lite, python3-picamera2. Start at boot with a systemd unit (see CAMERA_NODE.md).
Main Pi: CAMERA=http CAMERA_URL=http://stinger-cam.local:8080/still.jpg python3 stinger_run.py ..."""
import io, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from picamera2 import Picamera2
from gpiozero import AngularServo

# SG90 splash cover on GPIO 18: -90 closed (flap over the window), 0 open (flap swung aside). Angles are set at calibration.
servo = AngularServo(18, min_angle=-90, max_angle=90, min_pulse_width=0.0005, max_pulse_width=0.0025)
servo.angle = -90

cam = Picamera2()
cam.configure(cam.create_still_configuration(main={"size": (2304, 1296)}))
cam.start(); time.sleep(1.0)

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.split("?")[0] == "/cover":
            open_ = "state=open" in self.path
            servo.angle = 0 if open_ else -90; time.sleep(0.6)
            self.send_response(200); self.end_headers(); self.wfile.write(b"open" if open_ else b"closed"); return
        if self.path.split("?")[0] != "/still.jpg":
            self.send_response(404); self.end_headers(); return
        buf = io.BytesIO(); cam.capture_file(buf, format="jpeg")
        self.send_response(200); self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(buf.tell())); self.end_headers(); self.wfile.write(buf.getvalue())
    def log_message(self, *a): pass

HTTPServer(("0.0.0.0", 8080), H).serve_forever()
