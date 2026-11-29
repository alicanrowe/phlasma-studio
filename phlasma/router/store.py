"""Prompt history and the savings ledger, in one SQLite file in the data folder."""
import json, sqlite3, threading, time

SCHEMA = """
create table if not exists conv (id integer primary key, title text, created real, updated real);
create table if not exists msg (
  id integer primary key, conv integer not null, role text not null, content text not null, ts real,
  backend text, model text, route text, tok_in integer, tok_out integer,
  cost real, baseline real, ms integer, superseded integer default 0, estimated integer default 0);
create index if not exists msg_conv on msg(conv, id);
"""


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.db.executescript(SCHEMA)

    def _x(self, sql, args=()):
        with self.lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur

    def _q(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def new_conv(self, title):
        now = time.time()
        return self._x("insert into conv(title, created, updated) values (?,?,?)", (title[:80], now, now)).lastrowid

    def add(self, conv, role, content, **meta):
        if "route" in meta:
            meta["route"] = json.dumps(meta["route"])
        cols = ["conv", "role", "content", "ts"] + list(meta)
        vals = [conv, role, content, time.time()] + list(meta.values())
        mid = self._x(f"insert into msg({','.join(cols)}) values ({','.join('?' * len(cols))})", vals).lastrowid
        self._x("update conv set updated=? where id=?", (time.time(), conv))
        return mid

    def supersede(self, mid):
        """A redo on a stronger model replaces this answer: it stays in the ledger as pure cost."""
        self._x("update msg set superseded=1 where id=? and role='assistant'", (mid,))

    def message(self, mid):
        rows = self._q("select * from msg where id=?", (mid,))
        return rows[0] if rows else None

    def messages(self, conv, upto=None, live_only=False):
        sql = "select * from msg where conv=?"
        args = [conv]
        if upto is not None:
            sql += " and id<?"
            args.append(upto)
        if live_only:
            sql += " and superseded=0"
        rows = self._q(sql + " order by id", args)
        for r in rows:
            r["route"] = json.loads(r["route"]) if r["route"] else None
        return rows

    def convs(self, limit=100):
        return self._q("select c.*, (select count(*) from msg m where m.conv=c.id and m.role='user') as turns "
                       "from conv c order by updated desc limit ?", (limit,))

    def delete_conv(self, conv):
        self._x("delete from msg where conv=?", (conv,))
        self._x("delete from conv where id=?", (conv,))

    def stats(self):
        """Money view. saved = what the baseline model would have cost for the kept answers, minus everything spent
        (including answers that were redone). Unpriced calls count as 0 spent and are reported separately."""
        rows = self._q("select backend, superseded, count(*) n, sum(tok_in) tin, sum(tok_out) tout, "
                       "sum(coalesce(cost,0)) cost, sum(coalesce(baseline,0)) base, sum(cost is null) unpriced "
                       "from msg where role='assistant' group by backend, superseded")
        spent = sum(r["cost"] for r in rows)
        base = sum(r["base"] for r in rows if not r["superseded"])
        by = {}
        for r in rows:
            b = by.setdefault(r["backend"], {"n": 0, "tok_in": 0, "tok_out": 0, "cost": 0.0})
            b["n"] += r["n"]; b["tok_in"] += r["tin"] or 0; b["tok_out"] += r["tout"] or 0; b["cost"] += r["cost"]
        return {"spent": spent, "baseline": base, "saved": base - spent,
                "answers": sum(r["n"] for r in rows), "redone": sum(r["n"] for r in rows if r["superseded"]),
                "unpriced": sum(r["unpriced"] for r in rows), "by_backend": by}
