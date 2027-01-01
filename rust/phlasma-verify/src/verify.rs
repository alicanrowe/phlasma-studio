//! Port of phlasma/assure/verify.py (`_shape_ok`, `_verify`) and seal.py (`check_seal`). Same findings, same wording, same order.
use crate::canon;
use ed25519_dalek::{Signature, Verifier, VerifyingKey};
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};
use std::{fs::File, io::Read, path::Path};

pub struct Finding {
    pub ok: bool,
    pub text: String,
    pub rows: Option<Value>,
}

impl Finding {
    pub fn to_json(&self) -> Value {
        match &self.rows {
            Some(r) => json!({"ok": self.ok, "text": self.text, "rows": r}),
            None => json!({"ok": self.ok, "text": self.text}),
        }
    }
}

fn f(ok: bool, text: impl Into<String>) -> Finding {
    Finding { ok, text: text.into(), rows: None }
}
fn fr(ok: bool, text: impl Into<String>, rows: Value) -> Finding {
    Finding { ok, text: text.into(), rows: Some(rows) }
}

const STATUSES: [&str; 4] = ["verified_simulated", "verified_imported", "failed", "unverified"];

/// Python truthiness of a JSON value
fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|x| x != 0.0).unwrap_or(true),
        Value::String(s) => !s.is_empty(),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
    }
}

/// Python's `str(value)` as the f-strings in verify.py print it
fn py_str(v: Option<&Value>) -> String {
    match v {
        None | Some(Value::Null) => "None".into(),
        Some(Value::String(s)) => s.clone(),
        Some(Value::Bool(b)) => if *b { "True" } else { "False" }.into(),
        Some(o) => canon::canonical(o).unwrap_or_default(),
    }
}

/// `(rec.get(k) or {})` followed by `.get(...)`: Python raises AttributeError when the value is truthy and not a dict
fn obj_or_empty<'a>(v: Option<&'a Value>, empty: &'a Map<String, Value>) -> Result<&'a Map<String, Value>, String> {
    match v {
        None => Ok(empty),
        Some(x) if !truthy(x) => Ok(empty),
        Some(Value::Object(m)) => Ok(m),
        Some(_) => Err("AttributeError".into()),
    }
}

fn is_dict_or_absent(rec: &Map<String, Value>, k: &str) -> bool {
    rec.get(k).map_or(true, |v| v.is_object())
}

fn shape_ok(rec: &Value) -> bool {
    let Some(m) = rec.as_object() else { return false };
    let Some(reqs) = m.get("requirements").and_then(|r| r.as_array()) else { return false };
    if !reqs.iter().all(|r| r.is_object()) {
        return false;
    }
    if !["counts", "design", "traceability", "data_handling", "solver_benchmarks", "seal"].iter().all(|k| is_dict_or_absent(m, k)) {
        return false;
    }
    let str_or_absent = |r: &Value, k: &str| r.get(k).map_or(true, |v| v.is_string());
    if !reqs.iter().all(|r| str_or_absent(r, "id") && str_or_absent(r, "status")) {
        return false;
    }
    m.get("traceability").and_then(|t| t.as_object()).map_or(true, |t| t.get("input_sha256").map_or(true, |x| x.is_object()))
}

/// Python `a == b` for a JSON count against an integer
fn num_eq(v: Option<&Value>, n: usize) -> bool {
    match v {
        Some(Value::Number(x)) => x.as_f64() == Some(n as f64),
        Some(Value::Bool(b)) => (*b as usize) == n,
        _ => false,
    }
}

pub fn sha256_file(p: &Path) -> std::io::Result<String> {
    let mut h = Sha256::new();
    let mut fh = File::open(p)?;
    let mut buf = [0u8; 1 << 16];
    loop {
        let n = fh.read(&mut buf)?;
        if n == 0 {
            break;
        }
        h.update(&buf[..n]);
    }
    Ok(hex::encode(h.finalize()))
}

fn str_of<'a>(v: Option<&'a Value>) -> Option<&'a str> {
    v.and_then(|x| x.as_str())
}

pub fn digest_of(rec: &Map<String, Value>, meta: &Map<String, Value>) -> Result<String, String> {
    let body: Map<String, Value> = rec.iter().filter(|(k, _)| *k != "seal").map(|(k, v)| (k.clone(), v.clone())).collect();
    let doc = json!({"record": Value::Object(body), "meta": Value::Object(meta.clone())});
    let bytes = canon::canonical(&doc)?;
    Ok(hex::encode(Sha256::digest(bytes.as_bytes())))
}

fn verifies(s: &Map<String, Value>) -> bool {
    let (Some(pk), Some(sig), Some(dg)) = (str_of(s.get("public_key")), str_of(s.get("signature")), str_of(s.get("digest"))) else { return false };
    let (Ok(pk), Ok(sig), Ok(dg)) = (hex::decode(pk), hex::decode(sig), hex::decode(dg)) else { return false };
    let (Ok(pk), Ok(sig)) = (<[u8; 32]>::try_from(pk.as_slice()), <[u8; 64]>::try_from(sig.as_slice())) else { return false };
    VerifyingKey::from_bytes(&pk).and_then(|k| k.verify(&dg, &Signature::from_bytes(&sig))).is_ok()
}

fn check_seal(rec: &Map<String, Value>, expected: Option<&str>) -> Result<Vec<Finding>, String> {
    let Some(s) = rec.get("seal").filter(|s| truthy(s)).and_then(|s| s.as_object()) else { return Ok(vec![f(false, "record is not sealed")]) };
    let mut meta = Map::new();
    for k in ["prev_digest", "sealed_at", "signer", "tool"] {
        meta.insert(k.into(), s.get(k).cloned().unwrap_or(Value::Null));
    }
    let mut out = vec![f(Some(digest_of(rec, &meta)?.as_str()) == str_of(s.get("digest")), "record digest matches its contents")];
    if s.get("signature").map_or(false, truthy) {
        out.push(f(verifies(s), "Ed25519 signature is valid for this digest"));
        if let Some(e) = expected {
            out.push(f(str_of(s.get("public_key")) == Some(e), "signed by the expected key"));
        }
    } else if expected.is_some() {
        out.push(f(false, "a signature was expected and the record has none"));
    }
    Ok(out)
}

/// an imported row's status follows from the value, limit and operator printed beside it
fn number_agrees(r: &Map<String, Value>, empty: &Map<String, Value>) -> Result<bool, String> {
    let q = obj_or_empty(r.get("result"), empty)?;
    let status = str_of(r.get("status"));
    let (Some(v), Some(lim), Some(op)) = (q.get("value"), q.get("limit"), q.get("op")) else {
        return Ok(status != Some("verified_imported") && str_of(r.get("check")) != Some("imported"));
    };
    let (Some(v), Some(lim)) = (v.as_f64(), lim.as_f64()) else { return Ok(false) };
    if !v.is_finite() || !lim.is_finite() {
        return Ok(false);
    }
    let ok = match op.as_str() {
        Some("<=") => v <= lim,
        Some(">=") => v >= lim,
        _ => return Ok(false),
    };
    Ok(ok == (status == Some("verified_imported")))
}

pub struct Opts<'a> {
    /// directory the input files are relative to; None = do not re-hash inputs
    pub base: Option<&'a Path>,
    pub prev: Option<&'a Value>,
    pub expected_public_key: Option<&'a str>,
    pub require_sealed: bool,
}

pub fn verify(rec: &Value, o: &Opts) -> Vec<Finding> {
    if !shape_ok(rec) {
        return vec![f(false, "record has the structure of an evidence record")];
    }
    match run(rec.as_object().unwrap(), o) {
        Ok(v) => v,
        Err(e) => vec![f(false, format!("record could be checked ({e})"))],
    }
}

fn run(rec: &Map<String, Value>, o: &Opts) -> Result<Vec<Finding>, String> {
    let empty = Map::new();
    let mut out: Vec<Finding> = vec![];
    if rec.get("seal").map_or(false, truthy) || o.require_sealed {
        out.extend(check_seal(rec, o.expected_public_key)?);
    }
    if let Some(prev) = o.prev {
        let pm = prev.as_object().ok_or("AttributeError")?;
        let a = rec.get("seal").and_then(|s| s.get("prev_digest")).cloned().unwrap_or(Value::Null);
        let b = pm.get("seal").map(|s| s.as_object().map(|m| m.get("digest").cloned().unwrap_or(Value::Null)).ok_or("AttributeError")).transpose()?.unwrap_or(Value::Null);
        out.push(f(a == b, "linked to the previous revision's digest"));
    }
    let reqs: Vec<&Map<String, Value>> = rec["requirements"].as_array().unwrap().iter().map(|r| r.as_object().unwrap()).collect();
    out.push(f(!reqs.is_empty(), "record has at least one requirement"));
    let status = |r: &Map<String, Value>| r.get("status").and_then(|s| s.as_str()).map(|s| s.to_string());
    let id = |r: &Map<String, Value>| r.get("id").cloned().unwrap_or(Value::Null);
    let bad: Vec<Value> = reqs.iter().filter(|r| !status(r).map_or(false, |s| STATUSES.contains(&s.as_str()))).map(|r| id(r)).collect();
    out.push(fr(bad.is_empty(), "every requirement ends in a known status", Value::Array(bad)));
    let count = |s: &str| reqs.iter().filter(|r| status(r).as_deref() == Some(s)).count();
    let stated = rec.get("counts").and_then(|c| c.as_object()).unwrap_or(&empty);
    out.push(f(STATUSES.iter().all(|s| num_eq(stated.get(*s), count(s))), "stated counts equal the requirement rows"));
    let want = if count("failed") > 0 { "failed" } else if count("unverified") == 0 { "verified" } else { "not_fully_verified" };
    out.push(f(str_of(rec.get("status")) == Some(want), format!("stated status '{}' follows from the rows ('{}')", py_str(rec.get("status")), want)));
    let mut weak = vec![];
    for r in &reqs {
        if status(r).as_deref() == Some("verified_simulated") {
            let safety = obj_or_empty(r.get("safety"), &empty)?;
            if safety.get("p_pass").map_or(true, |v| v.is_null()) {
                weak.push(r.get("id").cloned().ok_or("KeyError")?);
            }
        }
    }
    out.push(fr(weak.is_empty(), "every simulated verdict carries a probability of passing", Value::Array(weak)));
    let mut noimp = vec![];
    for r in &reqs {
        if status(r).as_deref() == Some("verified_imported") {
            let result = obj_or_empty(r.get("result"), &empty)?;
            if !result.get("from").map_or(false, truthy) {
                noimp.push(r.get("id").cloned().ok_or("KeyError")?);
            }
        }
    }
    out.push(fr(noimp.is_empty(), "every imported number names where it came from", Value::Array(noimp)));
    let mut wrong = vec![];
    for r in &reqs {
        if matches!(status(r).as_deref(), Some("verified_imported") | Some("failed")) && !number_agrees(r, &empty)? {
            wrong.push(r.get("id").cloned().ok_or("KeyError")?);
        }
    }
    out.push(fr(wrong.is_empty(), "every imported number agrees with its own verdict", Value::Array(wrong)));
    let sb = rec.get("solver_benchmarks").and_then(|c| c.as_object()).unwrap_or(&empty);
    out.push(f(sb.get("pass_") == Some(&Value::Bool(true)), "solver benchmarks (textbook answers) passed when the record was made"));
    let tr = obj_or_empty(rec.get("traceability"), &empty)?;
    let (mut changed, mut gone) = (vec![], vec![]);
    match o.base {
        None => out.push(f(true, "input hashes NOT re-checked here (the input files are not held by this machine); the customer re-checks them with the files")),
        Some(base) => {
            if let Some(inputs) = tr.get("input_sha256").and_then(|x| x.as_object()) {
                for (p, h) in inputs {
                    let fp = base.join(p);
                    if !fp.exists() {
                        gone.push(Value::String(p.clone()));
                    } else if sha256_file(&fp).map_err(|e| format!("OSError {e}"))?.as_str() != h.as_str().unwrap_or("\u{0}") {
                        changed.push(Value::String(p.clone()));
                    }
                }
            }
            out.push(fr(changed.is_empty(), "input files are unchanged since the record was made", Value::Array(changed)));
        }
    }
    if !gone.is_empty() {
        out.push(fr(false, "input files are present to re-hash", Value::Array(gone)));
    }
    let missing = tr.get("inputs_missing");
    out.push(fr(!missing.map_or(false, truthy), "no input listed in the job was missing when the record was made", missing.cloned().unwrap_or(Value::Null)));
    let dh = obj_or_empty(rec.get("data_handling"), &empty)?;
    let class = dh.get("declared_class");
    out.push(f(!matches!(class, None | Some(Value::Null)) && str_of(class) != Some("undeclared"),
        format!("data class declared (is '{}')", if class.is_none() { "undeclared".to_string() } else { py_str(class) })));
    let ms = obj_or_empty(dh.get("marking_scan"), &empty)?;
    let findings = ms.get("findings");
    out.push(fr(!findings.map_or(false, truthy), "no classification / export-control / CUI markings found in text inputs", findings.cloned().unwrap_or(Value::Null)));
    Ok(out)
}

pub fn accepted(v: &[Finding]) -> bool {
    v.iter().all(|x| x.ok)
}
