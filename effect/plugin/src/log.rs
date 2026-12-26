//! Журнал: %APPDATA%\uRub\effect.log (на Mac — ~/Library/Application Support/uRub).
use std::io::Write;
use std::sync::Mutex;

static SEEN: Mutex<Vec<String>> = Mutex::new(vec![]);

fn path() -> Option<std::path::PathBuf> {
    let d = if let Some(p) = std::env::var_os("URUB_CONFIG") {
        p.into()
    } else if cfg!(target_os = "windows") {
        std::path::PathBuf::from(std::env::var_os("APPDATA")?).join("uRub")
    } else {
        std::path::PathBuf::from(std::env::var_os("HOME")?).join("Library/Application Support/uRub")
    };
    std::fs::create_dir_all(&d).ok()?;
    Some(d.join("effect.log"))
}

pub fn write(t: &str) {
    let Some(p) = path() else { return };
    if std::fs::metadata(&p).map(|m| m.len() > 500_000).unwrap_or(false) {
        let _ = std::fs::remove_file(&p);
    }
    if let Ok(mut f) = std::fs::OpenOptions::new().create(true).append(true).open(p) {
        let s = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
        let _ = writeln!(f, "{:02}:{:02}:{:02} UTC  {}", s / 3600 % 24, s / 60 % 60, s % 60, t);
    }
}

pub fn once(t: &str) {
    let mut s = SEEN.lock().unwrap_or_else(|p| p.into_inner());
    if !s.iter().any(|x| x == t) && s.len() < 50 {
        s.push(t.into());
        write(t);
    }
}
