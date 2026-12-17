//! Small framing helpers on iroh streams: JSON lines for control talk, length-prefixed frames for pairing.
use iroh::endpoint::{RecvStream, SendStream};
use serde_json::Value;

pub async fn read_line(r: &mut RecvStream, cap: usize) -> Result<Value, String> {
    let mut buf = Vec::new();
    let mut b = [0u8; 1];
    loop {
        match r.read(&mut b).await.map_err(|e| e.to_string())? {
            Some(1) => {
                if b[0] == b'\n' {
                    break;
                }
                buf.push(b[0]);
                if buf.len() > cap {
                    return Err("line too long".into());
                }
            }
            _ => return Err("closed".into()),
        }
    }
    serde_json::from_slice(&buf).map_err(|_| "bad line".to_string())
}

pub async fn write_line(w: &mut SendStream, v: &Value) -> Result<(), String> {
    let mut out = serde_json::to_vec(v).unwrap();
    out.push(b'\n');
    w.write_all(&out).await.map_err(|e| e.to_string())
}

pub async fn write_frame(w: &mut SendStream, data: &[u8]) -> Result<(), String> {
    w.write_all(&(data.len() as u32).to_be_bytes()).await.map_err(|e| e.to_string())?;
    w.write_all(data).await.map_err(|e| e.to_string())
}

pub async fn read_frame(r: &mut RecvStream, cap: usize) -> Result<Vec<u8>, String> {
    let mut n = [0u8; 4];
    r.read_exact(&mut n).await.map_err(|e| e.to_string())?;
    let n = u32::from_be_bytes(n) as usize;
    if n > cap {
        return Err("frame too big".into());
    }
    let mut buf = vec![0u8; n];
    r.read_exact(&mut buf).await.map_err(|e| e.to_string())?;
    Ok(buf)
}

/// Finish a stream and wait (bounded) until the peer has received all of it, so that closing the connection
/// afterwards cannot drop data still in flight.
pub async fn close_send(w: &mut SendStream) {
    let _ = w.finish();
    let _ = tokio::time::timeout(std::time::Duration::from_secs(10), w.stopped()).await;
}
