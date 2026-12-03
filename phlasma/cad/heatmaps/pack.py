import json, base64, zlib
J = lambda f: json.load(open(f))
w = {v: J(f"walls_{v}.json") for v in ("r8_pre_walls", "r8", "r9", "r11")}
pairs = [("geneva locking disc", "Drum lock disc", "r9", "r11"), ("geneva crank", "Drum crank", "r9", "r11"), ("geneva wheel", "Drum index wheel", "r9", "r11"),
         ("drum lamination", "Drum slice", "r8_pre_walls", "r8"), ("cradle cheek", "Cradle side plate", "r8_pre_walls", "r8"), ("Z bearing retainer", "Lift bearing retainer", "r8_pre_walls", "r8")]
json.dump([dict(label=l, before=w[a][k], after=w[b][k]) for k, l, a, b in pairs], open("site/walls.json", "w"))
for v, n in (("r9", "before"), ("r11", "after")):
    json.dump(J(f"machine_{v}.json"), open(f"site/machine_{n}.json", "w"))
json.dump(dict(before=J("tilt_r9.json"), after=J("tilt_r11.json")), open("site/tilt.json", "w"))
json.dump(J("clear_r11.json"), open("site/clear.json", "w"))
m = J("motors.json")
json.dump(dict(before=m["before"][0], after=m["after"][0], com_before=m["before"][1], com_after=m["after"][1]), open("site/motors.json", "w"))
