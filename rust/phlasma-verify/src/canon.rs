//! Canonical JSON, byte for byte what Python's
//! `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)` writes for a loaded JSON document.
//! The seal digest is a SHA-256 over these bytes, so every detail here (key order, float spelling, escapes) matters.
use serde_json::Value;

/// Python `repr(float)` (shortest round-trip digits; exponent form when the decimal point sits outside -3..=16).
pub fn py_float(f: f64) -> Result<String, String> {
    if !f.is_finite() {
        return Err("NaN or Infinity is not supported (fails closed)".into());
    }
    if f == 0.0 {
        return Ok(if f.is_sign_negative() { "-0.0" } else { "0.0" }.into());
    }
    let neg = f < 0.0;
    let e = format!("{:e}", f.abs()); // shortest round-trip digits, like "1.2345e-5"
    let (mant, exp) = e.split_once('e').ok_or("bad float format")?;
    let exp: i32 = exp.parse().map_err(|_| "bad exponent")?;
    let digits: String = mant.chars().filter(|c| *c != '.').collect();
    let decpt = exp + 1;
    let n = digits.len() as i32;
    let body = if (-3..=16).contains(&decpt) {
        if decpt <= 0 {
            format!("0.{}{}", "0".repeat((-decpt) as usize), digits)
        } else if decpt >= n {
            format!("{}{}.0", digits, "0".repeat((decpt - n) as usize))
        } else {
            format!("{}.{}", &digits[..decpt as usize], &digits[decpt as usize..])
        }
    } else {
        let m = if n == 1 { digits.clone() } else { format!("{}.{}", &digits[..1], &digits[1..]) };
        let x = decpt - 1;
        format!("{}e{}{:02}", m, if x < 0 { '-' } else { '+' }, x.abs())
    };
    Ok(if neg { format!("-{}", body) } else { body })
}

fn number(n: &serde_json::Number) -> Result<String, String> {
    let s = n.to_string(); // arbitrary_precision keeps the number exactly as written
    if s.contains(['.', 'e', 'E']) {
        let f: f64 = s.parse().map_err(|_| format!("bad number {s}"))?;
        py_float(f)
    } else if s == "-0" {
        Ok("0".into())
    } else {
        Ok(s) // Python ints are exact at any size
    }
}

fn string(s: &str, out: &mut String) {
    out.push('"');
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\u{8}' => out.push_str("\\b"),
            '\u{c}' => out.push_str("\\f"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
}

pub fn write(v: &Value, out: &mut String) -> Result<(), String> {
    match v {
        Value::Null => out.push_str("null"),
        Value::Bool(b) => out.push_str(if *b { "true" } else { "false" }),
        Value::Number(n) => out.push_str(&number(n)?),
        Value::String(s) => string(s, out),
        Value::Array(a) => {
            out.push('[');
            for (i, x) in a.iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                write(x, out)?;
            }
            out.push(']');
        }
        Value::Object(m) => {
            // sort_keys: UTF-8 byte order of the keys is Python's code-point order
            let mut kv: Vec<(&String, &Value)> = m.iter().collect();
            kv.sort_by(|a, b| a.0.as_bytes().cmp(b.0.as_bytes()));
            out.push('{');
            for (i, (k, x)) in kv.into_iter().enumerate() {
                if i > 0 {
                    out.push(',');
                }
                string(k, out);
                out.push(':');
                write(x, out)?;
            }
            out.push('}');
        }
    }
    Ok(())
}

pub fn canonical(v: &Value) -> Result<String, String> {
    let mut s = String::new();
    write(v, &mut s)?;
    Ok(s)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn floats_like_python() {
        for (f, want) in [(1.0, "1.0"), (0.1, "0.1"), (1e16, "1e+16"), (1e15, "1000000000000000.0"), (1e-5, "1e-05"), (0.0001, "0.0001"),
            (123456789012345678.0, "1.2345678901234568e+17"), (-2.5e-7, "-2.5e-07"), (1.5e300, "1.5e+300"), (100.0, "100.0"), (12345.678, "12345.678"),
            (5e-324, "5e-324"), (1.7976931348623157e308, "1.7976931348623157e+308")] {
            assert_eq!(py_float(f).unwrap(), want, "{f}");
        }
    }
}
