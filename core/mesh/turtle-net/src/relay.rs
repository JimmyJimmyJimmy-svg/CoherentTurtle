//! `turtle-net relay`: an iroh relay (HTTP only, unmodified iroh-relay server) plus the pairing rendezvous.
//! Used on loopback by the tests and, behind TLS on a separate machine, as the turtle relay (milestone N4).
//! It keeps nothing on disk except its own rendezvous key and logs no addresses or endpoint ids.
//!
//! Rendezvous protocol (ALPN turtle-net/pair/1, one bi stream, JSON lines then raw bytes):
//!   inviter: {"op":"open"}                -> {"nameplate": n}, later {"peer":"joined"}, then a byte pipe
//!   joiner:  {"op":"claim","nameplate":n} -> {"ok":true} then the byte pipe, or {"error":...}
//! A claim removes the slot whatever happens next (single use). Slots live 10 minutes.
use std::{
    collections::HashMap,
    net::SocketAddr,
    num::NonZeroU32,
    sync::{Arc, Mutex},
    time::{Duration, Instant},
};

use iroh::{
    endpoint::{presets, Connection, RecvStream, SendStream},
    Endpoint, EndpointId, RelayMode, RelayUrl,
};
use iroh_relay::server::{ClientRateLimit, Limits, RelayConfig, Server, ServerConfig};
use serde_json::json;

use crate::{
    load_key,
    pair::{PAIR_ALPN, SLOT_LIFE},
    wire::{close_send, read_line, write_line},
};

const MAX_SLOTS: usize = 900;
const OPEN_PER_ENDPOINT: usize = 3; // waiting codes one endpoint may hold at once (the host caps endpoints per address)
const OPENS_PER_MIN: u32 = 10; // per endpoint id
const CLAIMS_PER_MIN: u32 = 30; // per endpoint id
const PIPE_MAX: u64 = 256 * 1024; // bytes per direction per pairing

type Joiner = (SendStream, RecvStream, Connection);

// --slot-secs (tests: expiry) and --tap <file> (tests: proof that the rendezvous only ever sees ciphertext)
static SLOT: std::sync::OnceLock<Duration> = std::sync::OnceLock::new();
static TAP: std::sync::OnceLock<Option<Mutex<std::fs::File>>> = std::sync::OnceLock::new();

fn slot_life() -> Duration {
    *SLOT.get().unwrap_or(&SLOT_LIFE)
}

struct Slot {
    made: Instant,
    owner: EndpointId,
    tx: tokio::sync::oneshot::Sender<Joiner>,
}

#[derive(Default)]
struct State {
    slots: HashMap<u16, Slot>,
    minute: u64,
    opens: HashMap<EndpointId, u32>,
    claims: HashMap<EndpointId, u32>,
}

fn arg(args: &[String], flag: &str) -> Option<String> {
    args.iter().position(|a| a == flag).and_then(|i| args.get(i + 1)).cloned()
}

fn tick(st: &mut State) {
    let minute = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_secs() / 60;
    if st.minute != minute {
        st.minute = minute;
        st.opens.clear();
        st.claims.clear();
    }
    st.slots.retain(|_, s| s.made.elapsed() < slot_life());
}

async fn pipe(a_recv: RecvStream, mut b_send: SendStream) {
    let mut lim = a_recv.take(PIPE_MAX);
    let mut buf = vec![0u8; 16384];
    loop {
        let n = match lim.read(&mut buf).await {
            Ok(0) | Err(_) => break,
            Ok(n) => n,
        };
        if let Some(Some(t)) = TAP.get() {
            use std::io::Write;
            let _ = t.lock().unwrap().write_all(&buf[..n]);
        }
        if b_send.write_all(&buf[..n]).await.is_err() {
            break;
        }
    }
    close_send(&mut b_send).await;
}

use tokio::io::AsyncReadExt;

async fn say_and_close(send: &mut SendStream, v: serde_json::Value) -> Result<(), String> {
    write_line(send, &v).await?;
    close_send(send).await;
    Ok(())
}

async fn handle(st: Arc<Mutex<State>>, conn: Connection) -> Result<(), String> {
    let who = conn.remote_id();
    let (mut send, mut recv) = conn.accept_bi().await.map_err(|e| e.to_string())?;
    let v = read_line(&mut recv, 256).await?;
    match v.get("op").and_then(|o| o.as_str()) {
        Some("open") => {
            let (tx, rx) = tokio::sync::oneshot::channel();
            let np = {
                let mut s = st.lock().unwrap();
                tick(&mut s);
                let held = s.slots.values().filter(|x| x.owner == who).count();
                let n = s.opens.entry(who).or_insert(0);
                *n += 1;
                if held >= OPEN_PER_ENDPOINT {
                    Err("3 codes are already waiting; use one of them, or wait up to 10 minutes for them to expire")
                } else if *n > OPENS_PER_MIN || s.slots.len() >= MAX_SLOTS {
                    Err("busy; try again in a minute")
                } else {
                    let mut np;
                    loop {
                        np = 1 + (rand::random::<u16>() % 999);
                        if !s.slots.contains_key(&np) {
                            break;
                        }
                    }
                    s.slots.insert(np, Slot { made: Instant::now(), owner: who, tx });
                    Ok(np)
                }
            };
            let np = match np {
                Ok(np) => np,
                Err(why) => return say_and_close(&mut send, json!({"error": why})).await,
            };
            write_line(&mut send, &json!({"nameplate": np})).await?;
            // the code lives while its opener stays connected (at most the slot life): a disconnect frees it at once,
            // so reconnecting with fresh ids cannot pile up waiting codes
            let got = tokio::select! {
                r = tokio::time::timeout(slot_life(), rx) => r.ok().and_then(|r| r.ok()),
                _ = conn.closed() => None,
            };
            let Some((mut j_send, j_recv, j_conn)) = got else {
                let mut s = st.lock().unwrap();
                if s.slots.get(&np).is_some_and(|x| x.owner == who) {
                    s.slots.remove(&np);
                }
                return Ok(());
            };
            write_line(&mut send, &json!({"peer": "joined"})).await?;
            write_line(&mut j_send, &json!({"ok": true})).await?;
            let a = tokio::spawn(pipe(recv, j_send));
            let b = tokio::spawn(pipe(j_recv, send));
            let _ = tokio::time::timeout(slot_life(), async {
                let _ = a.await;
                let _ = b.await;
            })
            .await;
            drop(j_conn);
            Ok(())
        }
        Some("claim") => {
            let np = v.get("nameplate").and_then(|n| n.as_u64()).unwrap_or(0) as u16;
            let slot = {
                let mut s = st.lock().unwrap();
                tick(&mut s);
                let n = s.claims.entry(who).or_insert(0);
                *n += 1;
                if *n > CLAIMS_PER_MIN {
                    None
                } else {
                    s.slots.remove(&np) // single use: gone whatever happens next
                }
            };
            match slot {
                Some(slot) => {
                    let _ = slot.tx.send((send, recv, conn.clone()));
                    conn.closed().await;
                    Ok(())
                }
                None => say_and_close(&mut send, json!({"error": "no such code"})).await,
            }
        }
        _ => say_and_close(&mut send, json!({"error": "unknown op"})).await,
    }
}

pub async fn run(args: Vec<String>) -> Result<(), String> {
    let http: SocketAddr = arg(&args, "--http").ok_or("--http <ip:port> is required")?.parse().map_err(|_| "bad --http")?;
    let bind: SocketAddr = arg(&args, "--bind").ok_or("--bind <ip:port> is required")?.parse().map_err(|_| "bad --bind")?;
    let keyf = std::path::PathBuf::from(arg(&args, "--key").ok_or("--key <dir> is required")?);
    if let Some(s) = arg(&args, "--slot-secs") {
        let _ = SLOT.set(Duration::from_secs(s.parse().map_err(|_| "bad --slot-secs")?));
    }
    let _ = TAP.set(match arg(&args, "--tap") {
        Some(f) => Some(Mutex::new(std::fs::File::create(f).map_err(|e| e.to_string())?)),
        None => None,
    });
    std::fs::create_dir_all(&keyf).map_err(|e| e.to_string())?;
    let mut rc = RelayConfig::new(http);
    let mut rate = ClientRateLimit::new(NonZeroU32::new(256 * 1024).unwrap());
    rate.max_burst_bytes = NonZeroU32::new(2 * 1024 * 1024);
    let mut limits = Limits::default();
    limits.client_rx = Some(rate);
    rc.limits = limits;
    let mut cfg = ServerConfig::default();
    cfg.relay = Some(rc);
    let server = Server::spawn(cfg).await.map_err(|e| format!("relay: {e}"))?;
    let addr = server.http_addr().ok_or("relay has no http address")?;
    let url: RelayUrl = format!("http://{addr}").parse().map_err(|_| "relay url")?;

    let ep = Endpoint::builder(presets::Minimal)
        .secret_key(load_key(&keyf).map_err(|e| e.to_string())?)
        .alpns(vec![PAIR_ALPN.to_vec()])
        .relay_mode(RelayMode::custom([url.clone()]))
        .clear_ip_transports()
        .bind_addr(bind)
        .map_err(|e| format!("bind: {e}"))?
        .bind()
        .await
        .map_err(|e| format!("rendezvous: {e}"))?;
    println!("{}", json!({"ok": true, "relay": url.to_string(), "rendezvous": ep.id().to_string()}));
    use std::io::Write;
    let _ = std::io::stdout().flush();
    let st = Arc::new(Mutex::new(State::default()));
    while let Some(inc) = ep.accept().await {
        let st = st.clone();
        tokio::spawn(async move {
            let Ok(acc) = inc.accept() else { return };
            if let Ok(conn) = acc.await {
                let _ = handle(st, conn).await;
            }
        });
    }
    drop(server);
    Ok(())
}
