//! phlasma-verify: offline checker for sealed PHLASMA evidence records.
//!   phlasma-verify verify RECORD [--base DIR | --no-base] [--prev FILE] [--public-key HEX] [--allow-unsealed] [--json]
//!   phlasma-verify canon FILE        (prints the canonical JSON the seal digest is computed over)
//! Exit code: 0 accepted, 1 rejected, 2 usage or unreadable input.
mod canon;
mod verify;

use serde_json::Value;
use std::{path::PathBuf, process::exit};

const MAX_BYTES: u64 = 256 << 20;

fn load(p: &str) -> Result<Value, String> {
    let meta = std::fs::metadata(p).map_err(|e| format!("{p}: {e}"))?;
    if meta.len() > MAX_BYTES {
        return Err(format!("{p}: larger than 256 MiB, refused"));
    }
    let raw = std::fs::read_to_string(p).map_err(|e| format!("{p}: {e}"))?;
    serde_json::from_str(&raw).map_err(|e| format!("{p}: not valid JSON ({e})"))
}

fn usage() -> ! {
    eprintln!("usage: phlasma-verify verify RECORD [--base DIR | --no-base] [--prev FILE] [--public-key HEX] [--allow-unsealed] [--json]\n       phlasma-verify canon FILE");
    exit(2)
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.first().map(|s| s.as_str()) {
        Some("canon") if args.len() == 2 => match load(&args[1]).and_then(|v| canon::canonical(&v)) {
            Ok(s) => print!("{s}"),
            Err(e) => {
                eprintln!("{e}");
                exit(2)
            }
        },
        Some("verify") if args.len() >= 2 => cmd_verify(&args[1..]),
        _ => usage(),
    }
}

fn cmd_verify(a: &[String]) {
    let record = &a[0];
    let (mut base, mut no_base, mut prev, mut key, mut unsealed, mut json) = (None::<String>, false, None::<String>, None::<String>, false, false);
    let mut i = 1;
    while i < a.len() {
        let flag = a[i].as_str();
        let mut val = || {
            i += 1;
            a.get(i).cloned().unwrap_or_else(|| usage())
        };
        match flag {
            "--base" => base = Some(val()),
            "--no-base" => no_base = true,
            "--prev" => prev = Some(val()),
            "--public-key" => key = Some(val()),
            "--allow-unsealed" => unsealed = true,
            "--json" => json = true,
            _ => usage(),
        }
        i += 1;
    }
    let die = |e: String| -> ! {
        eprintln!("{e}");
        exit(2)
    };
    let rec = load(record).unwrap_or_else(|e| die(e));
    let prev = prev.map(|p| load(&p).unwrap_or_else(|e| die(e)));
    let base_dir: Option<PathBuf> = if no_base {
        None
    } else {
        Some(base.map(PathBuf::from).unwrap_or_else(|| PathBuf::from(record).parent().map(|p| p.to_path_buf()).filter(|p| !p.as_os_str().is_empty()).unwrap_or_else(|| PathBuf::from("."))))
    };
    let findings = verify::verify(&rec, &verify::Opts { base: base_dir.as_deref(), prev: prev.as_ref(), expected_public_key: key.as_deref(), require_sealed: !unsealed });
    let ok = verify::accepted(&findings);
    if json {
        println!("{}", serde_json::to_string_pretty(&Value::Array(findings.iter().map(|f| f.to_json()).collect())).unwrap());
    } else {
        for f in &findings {
            println!("{}  {}{}", if f.ok { "PASS" } else { "FAIL" }, f.text, f.rows.as_ref().filter(|r| !f.ok && r.as_array().map_or(true, |a| !a.is_empty())).map(|r| format!("  {r}")).unwrap_or_default());
        }
        println!("{}", if ok { "ACCEPTED" } else { "REJECTED" });
    }
    exit(if ok { 0 } else { 1 })
}
