"""Klipper extra: watches the load cell between the Z screw and the head, all the time, whatever moves Z (jog, G28, job). Copy to ~/klipper/klippy/extras/.

GUARD_ARM takes the present reading as "head hanging free". From then on a change of more than max_change_n, up or down, shuts Klipper down (motors off).
It reads raw counts, so it works before LOAD_CELL_CALIBRATE and LOAD_CELL_TARE does not move it. A cell that stops talking while armed is a stop too.

What it can't do: readings come 10 times a second in batches of 0.1 s, so 0.1 to 0.3 s pass before the stop. At 11 mm/s that is 1 to 3 mm. On the stones
(6 N/mm) that is in time. Steel on steel is not: the force then rises until the motor stalls, which only the motor current and the safety link limit.
Simulation only: never run with a real cell."""

G = 9.80665 / 1000.0
SILENT = 1.0            # s without a reading


class StingerGuard:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.limit = config.getfloat("max_change_n", 150.0, above=20.0, maxval=200.0)
        self.counts_per_n = config.getfloat("counts_per_n", 4380.0, above=0.0)
        self.zero, self.recent, self.seen, self.change = None, [], None, 0.0
        self.reactor = self.printer.get_reactor()
        self.cell = self.printer.load_object(config, "load_cell")
        self.printer.register_event_handler("klippy:ready", self._ready)
        self.printer.lookup_object("gcode").register_command("GUARD_ARM", self.cmd_GUARD_ARM, desc="Head hanging free: take this load cell reading as zero and start watching")

    def _ready(self):
        self.cell.add_client(self.on_samples)
        self.reactor.register_timer(self._silent, self.reactor.NOW)

    def scale(self):
        cpg = self.cell.get_counts_per_gram()
        return abs(cpg) / G if cpg else self.counts_per_n

    def on_samples(self, msg):
        for s in msg.get("data") or []:
            self.seen = self.reactor.monotonic()
            self.recent = (self.recent + [s[2]])[-5:]
            if self.zero is None:
                continue
            self.change = (s[2] - self.zero) / self.scale()
            if abs(self.change) > self.limit:
                self._stop("load on the head changed by %.0f N (limit %.0f): jam, or something under the head" % (abs(self.change), self.limit))
                break
        return True

    def _silent(self, eventtime):
        if self.zero is not None and eventtime - self.seen > SILENT:
            self._stop("load cell has stopped talking")
        return eventtime + 0.25

    def _stop(self, why):
        self.zero = None
        self.printer.invoke_shutdown("STINGER guard: %s. Look first, then FIRMWARE_RESTART" % (why,))

    def cmd_GUARD_ARM(self, gcmd):
        if gcmd.get_int("ONLY_IF_OFF", 0) and self.zero is not None:
            return
        if self.cell.get_sensor().get_mcu().is_fileoutput():          # Klipper's batch mode has no sensor
            self.zero, self.seen = 0.0, float("inf")
            return
        if len(self.recent) < 5 or self.reactor.monotonic() - self.seen > SILENT:
            raise gcmd.error("GUARD_ARM: no load cell readings. Check its cable")
        if (max(self.recent) - min(self.recent)) / self.scale() > 10.0:
            raise gcmd.error("GUARD_ARM: the reading is not steady. Hands off the head, then again")
        self.zero, self.change = sum(self.recent) / 5.0, 0.0

    def get_status(self, eventtime):
        return {"armed": self.zero is not None, "change_n": round(self.change, 1), "max_change_n": self.limit}


def load_config(config):
    return StingerGuard(config)
