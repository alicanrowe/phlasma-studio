"""Prompt history and the savings ledger, in one SQLite file in the data folder."""
import json, sqlite3, threading, time

SCHEMA = """
create table if not exists conv (id integer primary key, title text, created real, updated real);
create table if not exists msg (
  id integer primary key, conv integer not null, role text not null, content text not null, ts real,
  backend text, model text, route text, tok_in integer, tok_out integer,
  cost real, baseline real, ms integer, superseded integer default 0, estimated integer default 0,
  status text default 'done', job text, billing text, ok integer);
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

    def update(self, mid, **fields):
        if "route" in fields:
            fields["route"] = json.dumps(fields["route"])
        self._x(f"update msg set {','.join(k + '=?' for k in fields)} where id=?", list(fields.values()) + [mid])

    def interrupt_running(self):
        """After a restart nothing is running any more: whatever was mid-answer keeps its partial text and says so."""
        self._x("update msg set status='interrupted' where status='running'")

    def rate(self, mid, ok):
        self._x("update msg set ok=? where id=? and role='assistant'", (None if ok is None else int(bool(ok)), mid))

    def spent_since(self, ts):
        return self._q("select coalesce(sum(cost),0) s from msg where role='assistant' and ts>=?", (ts,))[0]["s"]

    def daily(self, since):
        """Finished answers per local day, billing class and backend, from `since` (a timestamp) on."""
        return self._q("select date(ts,'unixepoch','localtime') day, coalesce(billing,'free') billing, backend, count(*) n, "
                       "sum(coalesce(tok_in,0)+coalesce(tok_out,0)) tok, sum(coalesce(cost,0)) cost "
                       "from msg where role='assistant' and status!='running' and ts>=? group by day, billing, backend", (since,))

    def totals(self, since):
        """Finished answers per billing class and backend from `since` on."""
        return self._q("select coalesce(billing,'free') billing, backend, count(*) n, sum(coalesce(tok_in,0)+coalesce(tok_out,0)) tok "
                       "from msg where role='assistant' and status!='running' and ts>=? group by billing, backend", (since,))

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
        """Per backend: answers, tokens, spend, and outcomes. An answer counts as a success unless it was redone on
        another model, rated bad, or failed. cost_per_success is the number routing should be judged on: a cheap
        model that fails and gets redone is not cheap. saved = baseline cost of the successes minus all spend."""
        rows = self._q("select backend, billing, count(*) n, sum(tok_in) tin, sum(tok_out) tout, sum(coalesce(cost,0)) cost, "
                       "sum(case when superseded=0 and status='done' and coalesce(ok,1)=1 then 1 else 0 end) good, "
                       "sum(superseded) redone, sum(ok=0) bad, sum(ok=1) liked, sum(status in ('error','interrupted')) failed, "
                       "sum(case when superseded=0 and status='done' and coalesce(ok,1)=1 then coalesce(baseline,0) else 0 end) base, "
                       "avg(ms) ms from msg where role='assistant' and status!='running' group by backend")
        by = {}
        for r in rows:
            by[r["backend"]] = {"billing": r["billing"], "n": r["n"], "tok_in": r["tin"] or 0, "tok_out": r["tout"] or 0,
                                "cost": r["cost"], "success": r["good"], "redone": r["redone"] or 0, "bad": r["bad"] or 0,
                                "liked": r["liked"] or 0, "failed": r["failed"] or 0, "avg_ms": int(r["ms"] or 0),
                                "cost_per_success": (r["cost"] / r["good"]) if r["good"] else None}
        spent = sum(r["cost"] for r in rows)
        base = sum(r["base"] for r in rows)
        return {"spent": spent, "baseline": base, "saved": base - spent, "answers": sum(r["n"] for r in rows),
                "success": sum(r["good"] for r in rows), "by_backend": by}
