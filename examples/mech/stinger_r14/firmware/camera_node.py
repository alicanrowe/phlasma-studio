"""Runs on a Pi Zero 2 W (or any Pi) mounted on the bridge next to the camera. Serves one JPEG per request at /still.jpg.
Needs: Raspberry Pi OS Lite, python3-picamera2. Run as root (the ring needs it), started at boot
by a systemd unit. Main Pi: CAMERA_URL=http://stinger-cam.local:8080 python3 stinger_run.py ... (that address is the default)."""
import io, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from picamera2 import Picamera2
from gpiozero import AngularServo
from rpi_ws281x import PixelStrip, Color

ring = PixelStrip(24, 18, brightness=128)
ring.begin()
def ring_set(on):
    for i in range(24):
        ring.setPixelColor(i, Color(255, 255, 255) if on else Color(0, 0, 0))
    ring.show()
ring_set(False)

# Ring light: Adafruit NeoPixel Ring 24 on GPIO 18 (PWM0, rpi_ws281x, run as root), 5 V from this node's buck, 50 % brightness (about 0.7 A).
# SG90 splash cover on GPIO 13 (software PWM): fit the horn with the servo at -50 and the flap over the window; +50 swings it aside.
CLOSED, OPEN = -50, 50
servo = AngularServo(13, min_angle=-90, max_angle=90, min_pulse_width=0.0005, max_pulse_width=0.0025)
servo.angle = CLOSED

cam = Picamera2()                      # 4:3 from the whole IMX477 sensor (2 x 2 binned); stinger_run.py takes its scale from that
cam.configure(cam.create_still_configuration(main={"size": (2028, 1520)}))
cam.start(); time.sleep(1.0)

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.split("?")[0] == "/ring":
            ring_set("on=1" in self.path)
            self.send_response(200); self.end_headers(); self.wfile.write(b"ok"); return
        if self.path.split("?")[0] == "/cover":
            open_ = "state=open" in self.path
            servo.angle = OPEN if open_ else CLOSED; time.sleep(0.6)
            self.send_response(200); self.end_headers(); self.wfile.write(b"open" if open_ else b"closed"); return
        if self.path.split("?")[0] != "/still.jpg":
            self.send_response(404); self.end_headers(); return
        buf = io.BytesIO(); cam.capture_file(buf, format="jpeg")
        self.send_response(200); self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(buf.tell())); self.end_headers(); self.wfile.write(buf.getvalue())
    def log_message(self, *a): pass

HTTPServer(("0.0.0.0", 8080), H).serve_forever()
