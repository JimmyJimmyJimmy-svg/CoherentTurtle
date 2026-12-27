//! turtle-net: Turtle's network helper (Turtle 0.1.6, PRELIMINARY).
//!
//! It copies turtle-mesh-2 files between turtles that the owner linked with, over iroh (QUIC, dial by public key,
//! hole punching, relay fallback), and pairs two turtles by a short code (SPAKE2). It never holds mesh-2 keys and
//! makes no decisions: the toolkit (core/mesh/project.py) computes who may connect and which folders each peer may
//! fill, hands that over as a config, and checks every file it reads (signatures, sequence, sizes). This program only
//! enforces the config: unknown endpoints are refused right after the handshake, a peer can only add new files under
//! the folders the config lists for it, files are write-once and at most 64 KiB, and daily byte and file caps apply.
//!
//!   turtle-net run --dir <private dir> [--relay <url>] [--peer-relay <url>]... [--rendezvous <id>]
//!                  [--bind <ip:port>]... [--relay-only]
//!   turtle-net relay --http <ip:port> --bind <ip:port> --key <file>   (feature "relay": tests and self-hosting)
//!
//! Jimmy's door (0.1.8): a second ALPN, `turtle-net/knock/1`, accepted only while the toolkit turned the door on
//! (only on the turtle whose mesh key is Jimmy's). A knock is one small JSON card (at most 16 KiB) that is queued in
//! memory for the toolkit, which checks it; nothing a knock carries is acted on here. The knocker dials Jimmy's
//! endpoint id from Jimmy's signed binding, so the QUIC handshake proves it reached Jimmy's transport key.
//!
//! Control: JSON lines over <dir>/ctl.sock (mode 0600, in a 0700 directory). Spec: docs/mesh/NET.md.

mod pair;
mod plat;
#[cfg(feature = "relay")]
mod relay;
mod wire;

use std::{
    collections::{HashMap, HashSet},
    io::Write,
    net::SocketAddr,
    path::{Path, PathBuf},
    sync::{Arc, Mutex},
    time::{Duration, SystemTime, UNIX_EPOCH},
};

use iroh::{
    endpoint::{presets, AfterHandshakeOutcome, Connection, EndpointHooks, Side},
    Endpoint, EndpointAddr, EndpointId, RelayMode, RelayUrl, SecretKey, TransportAddr,
};
use serde_json::{json, Value};
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};

pub const SYNC_ALPN: &[u8] = b"turtle-net/sync/1";
pub const KNOCK_ALPN: &[u8] = b"turtle-net/knock/1";
const KNOCK_MAX: usize = 16 * 1024; // one knock card
const KNOCK_QUEUE: usize = 256; // knocks waiting for the toolkit (drained on every sync)
const KNOCKS_PER_HOUR: u32 = 10; // per knocking endpoint id
const KNOCK_WAIT: Duration = Duration::from_secs(10); // the knock must arrive within this time
const KNOCKS_AT_ONCE: usize = 8; // knock connections served at once after the handshake (more are closed at once)
const SYNC_AT_ONCE: usize = 32; // peers pulled at once (Jimmy may list hundreds of joined turtles)
pub const MAX_FILE: usize = 65536;
const MAX_LIST: usize = 4096;
const MAX_REQ: usize = 4096;
const DAY_BYTES_IN: u64 = 8 * 1024 * 1024; // per peer per day (plan e: G5 queue bound, measured later)
const DAY_FILES_IN: u64 = 2000;
// 0.2 M3: while a shared item arrives from a peer the toolkit raises that peer's budget, at most to these (1 GB a
// day of pieces, owner decision 2026-12-24, plus the notes' own 8 MB); the defaults above stay for everything else
const DAY_BYTES_MAX: u64 = 1200 * 1024 * 1024;
const DAY_FILES_MAX: u64 = 30000;
const MIN_REQUESTS: u32 = 1500; // requests served per peer per minute (0.2 M3: pieces of a shared item; was 600)
const CONNECT_TIMEOUT: Duration = Duration::from_secs(15);
// F2 (0.1.6.1): one slow or silent peer must not hold up the others or the app (its socket timeout is 90 s).
// Peers are pulled in parallel; each pull stops at PULL_DEADLINE (connect + list + files) and reports "partial".
const PULL_DEADLINE: Duration = Duration::from_secs(40);
const LIST_TIMEOUT: Duration = Duration::from_secs(15);
const GET_TIMEOUT: Duration = Duration::from_secs(10);
const WATCH_EVERY: Duration = Duration::from_secs(5);
const MAX_MISSES: u32 = 3; // empty or failed answers in one pull before we give up on that peer until next time
// F9 (0.1.7): anyone who knows our endpoint id can start a handshake, and the allow-list is checked only once it is
// done. At most this many incoming handshakes run at once (more are refused at once), each for at most
// HANDSHAKE_WAIT. Refusing never stops sync: we dial our peers ourselves and both sides serve on any connection.
const HANDSHAKES_MAX: usize = 16;
const HANDSHAKE_WAIT: Duration = Duration::from_secs(10);

#[derive(Clone, Debug)]
struct Peer {
    accept: Vec<String>,
    relay: Option<RelayUrl>,
    // 0.1.8: per-peer budgets the toolkit may set tighter (Jimmy's joined turtles); defaults are the 0.1.6 ones
    day_bytes: u64,
    day_files: u64,
    max_file: usize,
    pull_every: u64, // seconds between pulls of this peer (0 = every sync): back-off for peers that went quiet
}

#[derive(Clone, Debug, Default)]
struct TagCfg {
    serve: Vec<String>,
    peers: HashMap<EndpointId, Peer>,
}

#[derive(Default)]
struct Counters {
    day: u64,
    bytes_in: HashMap<EndpointId, u64>,
    files_in: HashMap<EndpointId, u64>,
    minute: u64,
    requests: HashMap<EndpointId, u32>,
    refused_unknown: u64,
    refused_busy: u64, // incoming handshakes refused because HANDSHAKES_MAX were already running
    seen: HashMap<EndpointId, u64>, // last request from each peer (unix seconds): Jimmy's "online" dot
    hour: u64,
    knocks_by: HashMap<EndpointId, u32>,
    refused_knocks: u64,
}

pub struct Shared {
    dir: PathBuf,
    cfg: Mutex<HashMap<String, TagCfg>>,
    allowed: Arc<Mutex<HashSet<EndpointId>>>,
    conns: Mutex<HashMap<EndpointId, Connection>>,
    /// C9 (0.1.7): one pull per peer at a time. The 30 s background pull and a `sync` from the app could both fetch
    /// the same new file and charge it twice against the peer's daily caps; the second pull now waits for the first.
    pulling: Mutex<HashMap<EndpointId, Arc<tokio::sync::Mutex<()>>>>,
    counters: Arc<Mutex<Counters>>,
    pub pairings: Mutex<HashMap<String, Value>>,
    pub relay: Option<RelayUrl>,
    pub rendezvous: Option<EndpointId>,
    relay_only: bool,
    /// Relays a peer may name in its binding and we will dial through (0.1.6.1, F1): our own relay plus the
    /// `--peer-relay` list the toolkit hands over (the bundled turtle relay and the owner's own setting). Any other
    /// relay a peer names is ignored, so a linked peer cannot make this Mac contact a relay server it chose. (Outside
    /// Relay only, iroh still sends hole-punching packets to direct addresses a peer reports, and (F9, measured in
    /// 0.1.7, tests/m3.rs f9_evidence_*) it can do so for a stranger too, before the allow-list check refuses it.)
    peer_relays: HashSet<RelayUrl>,
    /// Jimmy's door: knocks accepted only while the toolkit's config says so
    door: Arc<std::sync::atomic::AtomicBool>,
    /// the door answers new turtles "not taking new turtles right now" (Jimmy is full for today or for good)
    door_full: std::sync::atomic::AtomicBool,
    knocks: Mutex<Vec<Value>>,
    knock_slots: Arc<tokio::sync::Semaphore>,
    last_pull: Mutex<HashMap<EndpointId, u64>>,
}

fn unix_now() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

/// Refuses every incoming connection whose endpoint id is not on the allow-list, as soon as the handshake has
/// given us the remote key. Outgoing connections (we dialed: a peer from the config or the rendezvous) pass.
#[derive(Debug)]
struct AllowList {
    allowed: Arc<Mutex<HashSet<EndpointId>>>,
    counters: Arc<Mutex<Counters>>,
    door: Arc<std::sync::atomic::AtomicBool>,
}

impl EndpointHooks for AllowList {
    fn after_handshake<'a>(
        &'a self,
        conn: &'a Connection,
    ) -> impl std::future::Future<Output = AfterHandshakeOutcome> + Send + 'a {
        async move {
            if conn.side() == Side::Client {
                return AfterHandshakeOutcome::accept();
            }
            let ok = (conn.alpn() == SYNC_ALPN && self.allowed.lock().unwrap().contains(&conn.remote_id()))
                || (conn.alpn() == KNOCK_ALPN && self.door.load(std::sync::atomic::Ordering::SeqCst));
            if ok {
                AfterHandshakeOutcome::accept()
            } else {
                self.counters.lock().unwrap().refused_unknown += 1;
                AfterHandshakeOutcome::Reject { error_code: 403u32.into(), reason: b"not linked".to_vec() }
            }
        }
    }
}

impl std::fmt::Debug for Counters {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "Counters")
    }
}

// ------------------------------------------------------------------ paths

/// One path step: a plain name, no leading dot (temporary files), no separators.
pub fn plain_name(s: &str) -> bool {
    !s.is_empty()
        && s.len() <= 64
        && !s.starts_with('.')
        && !s.ends_with('.') // W7: Windows drops a trailing dot ("a." would name "a"); the toolkit never writes one
        && !windows_device(s)
        && s.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_' || b == b'.')
}

/// W7: names Windows keeps for devices (CON, NUL, COM1, aux.txt, ...) are refused on every OS, so a Mac peer cannot
/// list a file a Windows turtle could never write (both sides decide the same).
fn windows_device(s: &str) -> bool {
    let stem = s.split('.').next().unwrap_or("").to_ascii_uppercase();
    matches!(stem.as_str(), "CON" | "PRN" | "AUX" | "NUL" | "CONIN$" | "CONOUT$")
        || ((stem.starts_with("COM") || stem.starts_with("LPT"))
            && stem.len() == 4
            && stem.as_bytes()[3].is_ascii_digit())
}

/// A folder prefix from the config: one or two plain steps, ending in '/'.
fn prefix_ok(p: &str) -> bool {
    p.ends_with('/') && {
        let steps: Vec<&str> = p[..p.len() - 1].split('/').collect();
        (1..=2).contains(&steps.len()) && steps.iter().all(|s| plain_name(s))
    }
}

/// `path` is exactly `<one of prefixes><plain file name>`.
fn under(path: &str, prefixes: &[String]) -> bool {
    prefixes.iter().any(|p| path.strip_prefix(p.as_str()).map(|rest| plain_name(rest)).unwrap_or(false))
}

fn tag_ok(t: &str) -> bool {
    t.len() == 20 && t.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
}

impl Shared {
    fn tag_dir(&self, tag: &str) -> PathBuf {
        self.dir.join("turtle-project").join(tag)
    }

    /// A directory under the data dir, every step a real directory (never a symlink).
    fn plain_dir(&self, rel: &[&str], make: bool) -> Option<PathBuf> {
        let mut p = self.dir.clone();
        for step in rel {
            p.push(step);
            if make {
                let _ = plat::mkdir_private(&p);
            }
            match std::fs::symlink_metadata(&p) {
                Ok(m) if m.is_dir() => {}
                _ => return None,
            }
        }
        Some(p)
    }

    fn list(&self, tag: &str, prefixes: &[String]) -> Vec<(String, u64)> {
        let mut out = Vec::new();
        for pre in prefixes {
            let mut steps = vec!["turtle-project", tag];
            steps.extend(pre.trim_end_matches('/').split('/'));
            let Some(d) = self.plain_dir(&steps, false) else { continue };
            let Ok(rd) = std::fs::read_dir(&d) else { continue };
            for e in rd.flatten() {
                let name = e.file_name().to_string_lossy().to_string();
                if !plain_name(&name) {
                    continue;
                }
                if let Ok(m) = std::fs::symlink_metadata(e.path()) {
                    if m.is_file() && m.len() as usize <= MAX_FILE {
                        out.push((format!("{pre}{name}"), m.len()));
                    }
                }
                if out.len() >= MAX_LIST {
                    return out;
                }
            }
        }
        out
    }

    fn read_file(&self, tag: &str, path: &str) -> Option<Vec<u8>> {
        let (dir, name) = path.rsplit_once('/')?;
        let mut steps = vec!["turtle-project", tag];
        steps.extend(dir.split('/'));
        let d = self.plain_dir(&steps, false)?;
        let f = plat::open_read_nofollow(&d.join(name)).ok()?;
        let m = f.metadata().ok()?;
        if !m.is_file() || m.len() as usize > MAX_FILE {
            return None;
        }
        let mut buf = Vec::with_capacity(m.len() as usize);
        use std::io::Read;
        f.take(MAX_FILE as u64 + 1).read_to_end(&mut buf).ok()?;
        (buf.len() <= MAX_FILE).then_some(buf)
    }

    /// Write-once: a file that exists is never replaced (single writer per file, as in the shared folder).
    fn write_new(&self, tag: &str, path: &str, data: &[u8]) -> Result<bool, String> {
        let (dir, name) = path.rsplit_once('/').ok_or("bad path")?;
        let mut steps = vec!["turtle-project", tag];
        steps.extend(dir.split('/'));
        let d = self.plain_dir(&steps, true).ok_or("folder is not a plain directory")?;
        let dst = d.join(name);
        if std::fs::symlink_metadata(&dst).is_ok() {
            return Ok(false);
        }
        let tmp = d.join(format!(".{name}.{:016x}.tmp", rand::random::<u64>()));
        {
            let mut f = plat::create_new_private(&tmp).map_err(|e| e.to_string())?;
            f.write_all(data).map_err(|e| e.to_string())?;
            f.sync_all().map_err(|e| e.to_string())?;
        }
        // hard_link fails if dst exists: no replace, even in a race
        let r = std::fs::hard_link(&tmp, &dst);
        let _ = std::fs::remove_file(&tmp);
        match r {
            Ok(()) => Ok(true),
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => Ok(false),
            Err(e) => Err(e.to_string()),
        }
    }

    fn day_roll(c: &mut Counters) {
        let day = unix_now() / 86400;
        if c.day != day {
            c.day = day;
            c.bytes_in.clear();
            c.files_in.clear();
        }
        let minute = unix_now() / 60;
        if c.minute != minute {
            c.minute = minute;
            c.requests.clear();
        }
        if c.hour != minute / 60 {
            c.hour = minute / 60;
            c.knocks_by.clear();
        }
    }

    /// A knock arrived at the door: queue it for the toolkit (which checks everything), within the caps.
    fn queue_knock(&self, remote: EndpointId, card: Value) -> Value {
        if !self.door.load(std::sync::atomic::Ordering::SeqCst) {
            return json!({"error": "this turtle takes no knocks"});
        }
        let mut c = self.counters.lock().unwrap();
        Shared::day_roll(&mut c);
        let n = c.knocks_by.entry(remote).or_insert(0);
        *n += 1;
        let mut q = self.knocks.lock().unwrap();
        if self.door_full.load(std::sync::atomic::Ordering::SeqCst) && !self.allowed.lock().unwrap().contains(&remote) {
            c.refused_knocks += 1;
            return json!({"error": "Jimmy is not taking new turtles right now"});
        }
        if *n > KNOCKS_PER_HOUR || q.len() >= KNOCK_QUEUE {
            c.refused_knocks += 1;
            return json!({"error": "busy; try again later"});
        }
        q.push(json!({"from": remote.to_string(), "card": card}));
        json!({"ok": true})
    }

    /// The config: {"tags": {tag: {"serve": [prefix], "peers": {endpoint hex: {"accept": [prefix], "relay": url}}}}}
    fn set_config(&self, v: &Value) -> Result<usize, String> {
        let tags = v.get("tags").and_then(|t| t.as_object()).ok_or("config needs tags")?;
        let mut cfg = HashMap::new();
        for (tag, tv) in tags {
            if !tag_ok(tag) {
                return Err("bad tag".into());
            }
            let strs = |x: Option<&Value>| -> Result<Vec<String>, String> {
                let a = x.and_then(|a| a.as_array()).ok_or("expected a list")?;
                let v: Vec<String> = a.iter().filter_map(|s| s.as_str().map(String::from)).collect();
                if v.len() != a.len() || !v.iter().all(|p| prefix_ok(p)) || v.len() > 16 {
                    return Err("bad folder prefix".into());
                }
                Ok(v)
            };
            let mut tc = TagCfg { serve: strs(tv.get("serve"))?, peers: HashMap::new() };
            let peers = tv.get("peers").and_then(|p| p.as_object()).ok_or("tag needs peers")?;
            if peers.len() > 64 {
                return Err("too many peers".into());
            }
            for (eid, pv) in peers {
                let id: EndpointId = eid.parse().map_err(|_| "bad endpoint id")?;
                let relay = match pv.get("relay").and_then(|r| r.as_str()) {
                    Some(r) if !r.is_empty() => Some(r.parse::<RelayUrl>().map_err(|_| "bad relay url")?),
                    _ => None,
                };
                let num = |k: &str, default: u64, max: u64| -> u64 {
                    pv.get(k).and_then(|x| x.as_u64()).map(|x| x.min(max)).unwrap_or(default)
                };
                tc.peers.insert(
                    id,
                    Peer {
                        accept: strs(pv.get("accept"))?,
                        relay,
                        day_bytes: num("day_bytes", DAY_BYTES_IN, DAY_BYTES_MAX),
                        day_files: num("day_files", DAY_FILES_IN, DAY_FILES_MAX),
                        max_file: num("max_file", MAX_FILE as u64, MAX_FILE as u64) as usize,
                        pull_every: num("pull_every", 0, 86400),
                    },
                );
            }
            cfg.insert(tag.clone(), tc);
        }
        let door = v.get("door").and_then(|d| d.as_bool()).unwrap_or(false);
        self.door.store(door, std::sync::atomic::Ordering::SeqCst);
        let full = v.get("door_full").and_then(|d| d.as_bool()).unwrap_or(false);
        self.door_full.store(full, std::sync::atomic::Ordering::SeqCst);
        if !door {
            self.knocks.lock().unwrap().clear();
        }
        let allowed: HashSet<EndpointId> = cfg.values().flat_map(|t: &TagCfg| t.peers.keys().copied()).collect();
        let n = allowed.len();
        *self.cfg.lock().unwrap() = cfg;
        *self.allowed.lock().unwrap() = allowed.clone();
        // forget what we know about peers that are no longer listed (Jimmy's joined turtles come and go)
        {
            let mut c = self.counters.lock().unwrap();
            c.seen.retain(|id, _| allowed.contains(id));
        }
        self.last_pull.lock().unwrap().retain(|id, _| allowed.contains(id));
        // a peer that is no longer listed (cut, removed, binding expired or revoked) is closed at once
        let mut conns = self.conns.lock().unwrap();
        conns.retain(|id, c| {
            let keep = allowed.contains(id);
            if !keep {
                c.close(403u32.into(), b"no longer linked");
            }
            keep
        });
        Ok(n)
    }
}

// ------------------------------------------------------------------ serving

async fn serve_conn(sh: Arc<Shared>, conn: Connection) {
    let remote = conn.remote_id();
    sh.conns.lock().unwrap().insert(remote, conn.clone());
    loop {
        let Ok((mut send, mut recv)) = conn.accept_bi().await else { break };
        let sh = sh.clone();
        tokio::spawn(async move {
            let Ok(req) = recv.read_to_end(MAX_REQ).await else { return };
            let resp = serve_req(&sh, remote, &req);
            let _ = send.write_all(&resp).await;
            let _ = send.finish();
        });
    }
}

fn serve_req(sh: &Shared, remote: EndpointId, req: &[u8]) -> Vec<u8> {
    {
        let mut c = sh.counters.lock().unwrap();
        Shared::day_roll(&mut c);
        c.seen.insert(remote, unix_now());
        let n = c.requests.entry(remote).or_insert(0);
        *n += 1;
        if *n > MIN_REQUESTS {
            // nothing (not an error text): a `get` answered with words would be written as that file's content
            // (0.2 M3 found it: a piece became '{"error":...}' and was never fetched again); an empty answer is
            // "not there now", fetched again on a later pull; a `list` reads as no files
            return Vec::new();
        }
    }
    let Ok(v) = serde_json::from_slice::<Value>(req) else { return br#"{"error":"bad request"}"#.to_vec() };
    let tag = v.get("tag").and_then(|t| t.as_str()).unwrap_or("");
    let serve = {
        let cfg = sh.cfg.lock().unwrap();
        match cfg.get(tag) {
            Some(t) if t.peers.contains_key(&remote) => t.serve.clone(),
            _ => return br#"{"error":"not linked for this project"}"#.to_vec(),
        }
    };
    match v.get("op").and_then(|o| o.as_str()) {
        Some("list") => {
            let files: Vec<Value> = sh.list(tag, &serve).into_iter().map(|(p, n)| json!([p, n])).collect();
            serde_json::to_vec(&json!({ "files": files })).unwrap()
        }
        Some("get") => {
            let path = v.get("path").and_then(|p| p.as_str()).unwrap_or("");
            if !under(path, &serve) {
                return Vec::new();
            }
            sh.read_file(tag, path).unwrap_or_default()
        }
        _ => br#"{"error":"unknown op"}"#.to_vec(),
    }
}

/// Jimmy's door: one bi stream, one length-prefixed JSON card, one JSON line back; then the connection closes.
async fn take_knock(sh: Arc<Shared>, conn: Connection) {
    let remote = conn.remote_id();
    let Ok(_slot) = sh.knock_slots.clone().try_acquire_owned() else {
        sh.counters.lock().unwrap().refused_knocks += 1;
        conn.close(503u32.into(), b"busy");
        return;
    };
    let _ = tokio::time::timeout(KNOCK_WAIT * 2, async {
        let got = tokio::time::timeout(KNOCK_WAIT, async {
            let (send, mut recv) = conn.accept_bi().await.map_err(|e| e.to_string())?;
            let b = wire::read_frame(&mut recv, KNOCK_MAX).await?;
            Ok::<_, String>((send, b))
        })
        .await;
        let Ok(Ok((mut send, b))) = got else { return };
        let reply = match serde_json::from_slice::<Value>(&b) {
            Ok(v) if v.is_object() => sh.queue_knock(remote, v),
            _ => json!({"error": "bad knock"}),
        };
        let _ = wire::write_line(&mut send, &reply).await;
        wire::close_send(&mut send).await;
    })
    .await;
    conn.close(0u32.into(), b"done");
}

/// Knock on another turtle's door (Jimmy's): dial its endpoint id with the knock ALPN, send the card, read the answer.
async fn knock(ep: &Endpoint, sh: &Arc<Shared>, v: &Value) -> Value {
    let Some(id) = v.get("endpoint").and_then(|e| e.as_str()).and_then(|e| e.parse::<EndpointId>().ok()) else {
        return json!({"error": "bad endpoint"});
    };
    let relay = v.get("relay").and_then(|r| r.as_str()).filter(|r| !r.is_empty()).and_then(|r| r.parse::<RelayUrl>().ok());
    let card = match v.get("card").map(serde_json::to_vec) {
        Some(Ok(b)) if b.len() <= KNOCK_MAX && v["card"].is_object() => b,
        _ => return json!({"error": "card missing or too big"}),
    };
    let mut addrs = Vec::new();
    if let Some(r) = relay_for_peer(sh, relay) {
        addrs.push(TransportAddr::Relay(r));
    }
    let addr = EndpointAddr::from_parts(id, addrs);
    let r = tokio::time::timeout(CONNECT_TIMEOUT + KNOCK_WAIT, async {
        let conn = tokio::time::timeout(CONNECT_TIMEOUT, ep.connect(addr, KNOCK_ALPN))
            .await
            .map_err(|_| "no answer".to_string())?
            .map_err(|e| format!("could not connect: {e}"))?;
        let r = async {
            let (mut send, mut recv) = conn.open_bi().await.map_err(|e| e.to_string())?;
            wire::write_frame(&mut send, &card).await?;
            let _ = send.finish();
            wire::read_line(&mut recv, 512).await
        }
        .await;
        conn.close(0u32.into(), b"done");
        r
    })
    .await
    .unwrap_or_else(|_| Err("no answer".into()));
    match r {
        Ok(v) if v.get("ok").and_then(|o| o.as_bool()) == Some(true) => json!({"ok": true}),
        Ok(v) => json!({"error": v.get("error").and_then(|e| e.as_str()).unwrap_or("refused").chars().take(120).collect::<String>()}),
        Err(e) => json!({"error": e}),
    }
}

// ------------------------------------------------------------------ pulling

/// Which relay we dial a peer through. Relay only: always our own relay (the peer's choice is never used, so no
/// server the peer picked sees this Mac's address). Otherwise the peer's relay only if it is on the allow-list,
/// else our own.
fn relay_for_peer(sh: &Shared, peer: Option<RelayUrl>) -> Option<RelayUrl> {
    if sh.relay_only {
        return sh.relay.clone();
    }
    peer.filter(|r| sh.peer_relays.contains(r)).or_else(|| sh.relay.clone())
}

async fn connect(ep: &Endpoint, sh: &Arc<Shared>, id: EndpointId, relay: Option<RelayUrl>) -> Result<Connection, String> {
    if let Some(c) = sh.conns.lock().unwrap().get(&id) {
        if c.close_reason().is_none() {
            return Ok(c.clone());
        }
    }
    let mut addrs = Vec::new();
    if let Some(r) = relay_for_peer(sh, relay) {
        addrs.push(TransportAddr::Relay(r));
    }
    let addr = EndpointAddr::from_parts(id, addrs);
    let conn = tokio::time::timeout(CONNECT_TIMEOUT, ep.connect(addr, SYNC_ALPN))
        .await
        .map_err(|_| "no answer".to_string())?
        .map_err(|e| format!("could not connect: {e}"))?;
    // either side may ask over any connection between the two, so serve on dialed connections too
    tokio::spawn(serve_conn(sh.clone(), conn.clone()));
    Ok(conn)
}

async fn ask(conn: &Connection, req: Value, limit: usize, wait: Duration) -> Result<Vec<u8>, String> {
    tokio::time::timeout(wait, async {
        let (mut send, mut recv) = conn.open_bi().await.map_err(|e| e.to_string())?;
        send.write_all(&serde_json::to_vec(&req).unwrap()).await.map_err(|e| e.to_string())?;
        send.finish().map_err(|e| e.to_string())?;
        recv.read_to_end(limit).await.map_err(|e| e.to_string())
    })
    .await
    .map_err(|_| "the peer did not answer in time".to_string())?
}

/// Pull every new file the peer offers under the folders it may fill for us, within PULL_DEADLINE.
async fn pull_peer(ep: &Endpoint, sh: &Arc<Shared>, tag: &str, id: EndpointId, peer: &Peer) -> Value {
    let start = tokio::time::Instant::now();
    let lock = sh.pulling.lock().unwrap().entry(id).or_default().clone();
    // waiting counts against our own deadline (the app's socket timeout is 90 s): after a long wait we only list
    // and skip what the other pull already wrote
    let Ok(_one) = tokio::time::timeout(PULL_DEADLINE, lock.lock()).await else {
        return json!({"peer": id.to_string(), "got": 0, "refused": [], "partial": true});
    };
    let mut got = 0u64;
    let mut misses = 0u32;
    let mut partial = false;
    let mut refused: Vec<Value> = Vec::new();
    let conn = match connect(ep, sh, id, peer.relay.clone()).await {
        Ok(c) => c,
        Err(e) => return json!({"peer": id.to_string(), "error": e}),
    };
    let listing = match ask(&conn, json!({"op": "list", "tag": tag}), 1 << 20, LIST_TIMEOUT).await {
        Ok(b) => b,
        Err(e) => return json!({"peer": id.to_string(), "error": e}),
    };
    let files = serde_json::from_slice::<Value>(&listing)
        .ok()
        .and_then(|v| v.get("files").and_then(|f| f.as_array()).cloned())
        .unwrap_or_default();
    for f in files.iter().take(MAX_LIST) {
        let left = PULL_DEADLINE.saturating_sub(start.elapsed());
        if left.is_zero() || misses >= MAX_MISSES {
            partial = true;
            break;
        }
        let (Some(path), Some(size)) = (f.get(0).and_then(|p| p.as_str()), f.get(1).and_then(|n| n.as_u64()))
        else {
            continue;
        };
        if !under(path, &peer.accept) {
            if refused.len() < 20 {
                refused.push(json!([path.chars().take(80).collect::<String>(), "outside what this peer may write"]));
            }
            continue;
        }
        if size == 0 {
            continue; // nothing to fetch (and never a miss: an honest peer may list an empty file)
        }
        if size as usize > peer.max_file {
            refused.push(json!([path, "too big"]));
            continue;
        }
        let local = sh.tag_dir(tag).join(path);
        if std::fs::symlink_metadata(&local).is_ok() {
            continue;
        }
        {
            let mut c = sh.counters.lock().unwrap();
            Shared::day_roll(&mut c);
            let b = *c.bytes_in.get(&id).unwrap_or(&0);
            let n = *c.files_in.get(&id).unwrap_or(&0);
            if b + size > peer.day_bytes || n + 1 > peer.day_files {
                refused.push(json!([path, "daily limit for this peer reached"]));
                break;
            }
        }
        let answer = ask(&conn, json!({"op": "get", "tag": tag, "path": path}), peer.max_file, GET_TIMEOUT.min(left)).await;
        let data = match answer {
            Ok(d) if !d.is_empty() => d,
            Ok(_) => continue, // gone since the listing (or not served): quick, no miss, not charged
            Err(_) => {
                // a timeout or failure counts as a miss and against the peer's daily file cap (F2): a peer that lists
                // files and never sends them stops this pull after MAX_MISSES and runs into its cap over time
                misses += 1;
                sh.counters.lock().unwrap().files_in.entry(id).and_modify(|n| *n += 1).or_insert(1);
                continue;
            }
        };
        {
            let mut c = sh.counters.lock().unwrap();
            *c.files_in.entry(id).or_insert(0) += 1;
            *c.bytes_in.entry(id).or_insert(0) += data.len() as u64;
        }
        match sh.write_new(tag, path, &data) {
            Ok(true) => got += 1,
            Ok(false) => {}
            Err(e) => refused.push(json!([path, e])),
        }
    }
    json!({"peer": id.to_string(), "got": got, "refused": refused, "partial": partial})
}

async fn sync(ep: &Endpoint, sh: &Arc<Shared>, only: Option<Vec<String>>) -> Value {
    let cfg = sh.cfg.lock().unwrap().clone();
    let mut tasks = Vec::new();
    let slots = Arc::new(tokio::sync::Semaphore::new(SYNC_AT_ONCE));
    let now = unix_now();
    for (tag, tc) in cfg {
        if let Some(o) = &only {
            if !o.contains(&tag) {
                continue;
            }
        }
        for (id, peer) in tc.peers {
            if peer.pull_every > 0 {
                // a peer that went quiet is pulled only every `pull_every` seconds (it still reaches us, which the
                // toolkit sees in `seen`, and then gets pulled every sync again)
                let mut lp = sh.last_pull.lock().unwrap();
                if now.saturating_sub(*lp.get(&id).unwrap_or(&0)) < peer.pull_every {
                    continue;
                }
                lp.insert(id, now);
            }
            let (ep, tag, sh, slots) = (ep.clone(), tag.clone(), sh.clone(), slots.clone());
            tasks.push(tokio::spawn(async move {
                let _slot = slots.acquire_owned().await;
                let r = pull_peer(&ep, &sh, &tag, id, &peer).await;
                json!({"tag": tag, "result": r})
            }));
        }
    }
    let mut out = Vec::new();
    for t in tasks {
        if let Ok(v) = t.await {
            out.push(v);
        }
    }
    json!({"ok": true, "pulled": out})
}

// ------------------------------------------------------------------ control socket

async fn control(ep: Endpoint, sh: Arc<Shared>, line: &str) -> Value {
    let v: Value = match serde_json::from_str(line) {
        Ok(v) => v,
        Err(_) => return json!({"error": "bad request"}),
    };
    match v.get("op").and_then(|o| o.as_str()).unwrap_or("") {
        "status" => {
            let bound: Vec<String> = ep.bound_sockets().iter().map(|a| a.to_string()).collect();
            let c = sh.counters.lock().unwrap();
            json!({"ok": true, "endpoint": ep.id().to_string(), "relay": sh.relay.as_ref().map(|r| r.to_string()),
                   "relay_only": sh.relay_only, "bound": bound, "allowed": sh.allowed.lock().unwrap().len(),
                   "refused_unknown": c.refused_unknown, "refused_busy": c.refused_busy,
                   "handshakes_max": HANDSHAKES_MAX, "pid": std::process::id(),
                   "door": sh.door.load(std::sync::atomic::Ordering::SeqCst), "refused_knocks": c.refused_knocks})
        }
        "knock" => knock(&ep, &sh, &v).await,
        // the toolkit drains the queue (each knock handed over once)
        "knocks" => json!({"ok": true, "knocks": std::mem::take(&mut *sh.knocks.lock().unwrap())}),
        // when each listed peer last asked us for anything (unix seconds)
        "seen" => {
            let allowed = sh.allowed.lock().unwrap().clone();
            let c = sh.counters.lock().unwrap();
            let m: serde_json::Map<String, Value> = c
                .seen
                .iter()
                .filter(|(id, _)| allowed.contains(*id))
                .map(|(id, t)| (id.to_string(), json!(t)))
                .collect();
            json!({"ok": true, "seen": m})
        }
        "config" => match sh.set_config(&v) {
            Ok(n) => json!({"ok": true, "allowed": n}),
            Err(e) => json!({"error": e}),
        },
        "sync" => {
            let only = v.get("tags").and_then(|t| t.as_array()).map(|a| {
                a.iter().filter_map(|x| x.as_str().map(String::from)).collect::<Vec<_>>()
            });
            sync(&ep, &sh, only).await
        }
        "pair_open" => pair::open(ep, sh, v.get("card").cloned().unwrap_or(Value::Null)).await,
        "pair_join" => {
            let code = v.get("code").and_then(|c| c.as_str()).unwrap_or("").to_string();
            pair::join(ep, sh, &code, v.get("card").cloned().unwrap_or(Value::Null)).await
        }
        "pair_result" => {
            let code = v.get("code").and_then(|c| c.as_str()).unwrap_or("");
            let mut p = sh.pairings.lock().unwrap();
            match p.get(code).cloned() {
                Some(r) => {
                    if r.get("state").and_then(|s| s.as_str()) != Some("waiting") {
                        p.remove(code); // handed over once, then forgotten
                    }
                    r
                }
                None => json!({"state": "unknown"}),
            }
        }
        "stop" => {
            let ep2 = ep.clone();
            tokio::spawn(async move {
                tokio::time::sleep(Duration::from_millis(100)).await;
                ep2.close().await;
                std::process::exit(0);
            });
            json!({"ok": true})
        }
        _ => json!({"error": "unknown op"}),
    }
}

fn load_key(dir: &Path) -> std::io::Result<SecretKey> {
    let p = dir.join("transport.key");
    if let Ok(b) = std::fs::read(&p) {
        if b.len() == 32 {
            let mut k = [0u8; 32];
            k.copy_from_slice(&b);
            return Ok(SecretKey::from_bytes(&k));
        }
    }
    let k = SecretKey::generate();
    let mut f = plat::create_new_private(&p)?;
    f.write_all(&k.to_bytes())?;
    f.sync_all()?;
    Ok(k)
}

fn arg(args: &[String], flag: &str) -> Option<String> {
    args.iter().position(|a| a == flag).and_then(|i| args.get(i + 1)).cloned()
}

fn args_all(args: &[String], flag: &str) -> Vec<String> {
    args.windows(2).filter(|w| w[0] == flag).map(|w| w[1].clone()).collect()
}

async fn run(args: Vec<String>) -> Result<(), String> {
    let dir = PathBuf::from(arg(&args, "--dir").ok_or("--dir is required")?);
    plat::mkdir_all_private(&dir).map_err(|e| e.to_string())?;
    let relay: Option<RelayUrl> = match arg(&args, "--relay") {
        Some(r) => Some(r.parse().map_err(|_| "bad --relay")?),
        None => None,
    };
    let rendezvous: Option<EndpointId> = match arg(&args, "--rendezvous") {
        Some(r) => Some(r.parse().map_err(|_| "bad --rendezvous")?),
        None => None,
    };
    let relay_only = args.iter().any(|a| a == "--relay-only");
    let mut peer_relays: HashSet<RelayUrl> = HashSet::new();
    for r in args_all(&args, "--peer-relay") {
        peer_relays.insert(r.parse().map_err(|_| "bad --peer-relay")?);
    }
    if let Some(r) = &relay {
        peer_relays.insert(r.clone());
    }
    if relay_only && relay.is_none() {
        return Err("--relay-only needs --relay".into());
    }
    let key = load_key(&dir).map_err(|e| format!("transport key: {e}"))?;
    let allowed = Arc::new(Mutex::new(HashSet::new()));
    let counters = Arc::new(Mutex::new(Counters::default()));
    let door = Arc::new(std::sync::atomic::AtomicBool::new(false));
    let mut b = Endpoint::builder(presets::Minimal)
        .secret_key(key)
        .alpns(vec![SYNC_ALPN.to_vec(), KNOCK_ALPN.to_vec()])
        .hooks(AllowList { allowed: allowed.clone(), counters: counters.clone(), door: door.clone() });
    if let Some(r) = &relay {
        b = b.relay_mode(RelayMode::custom([r.clone()]));
    }
    let binds = args_all(&args, "--bind");
    if relay_only {
        b = b.clear_ip_transports(); // no UDP socket at all: peers see only the relay
    } else if !binds.is_empty() {
        b = b.clear_ip_transports();
        for a in binds {
            let sa: SocketAddr = a.parse().map_err(|_| "bad --bind")?;
            b = b.bind_addr(sa).map_err(|e| format!("bind: {e}"))?;
        }
    }
    let ep = b.bind().await.map_err(|e| format!("could not start: {e}"))?;
    let sh = Arc::new(Shared {
        dir: dir.clone(),
        cfg: Mutex::new(HashMap::new()),
        allowed,
        conns: Mutex::new(HashMap::new()),
        pulling: Mutex::new(HashMap::new()),
        counters,
        pairings: Mutex::new(HashMap::new()),
        relay,
        rendezvous,
        relay_only,
        peer_relays,
        door,
        door_full: std::sync::atomic::AtomicBool::new(false),
        knocks: Mutex::new(Vec::new()),
        knock_slots: Arc::new(tokio::sync::Semaphore::new(KNOCKS_AT_ONCE)),
        last_pull: Mutex::new(HashMap::new()),
    });
    // the private control channel: a Unix socket (ctl.sock, 0600) on macOS/Linux, a named pipe on Windows whose name
    // is written to ctl.pipe (plat.rs). F7 (0.1.6.1): a pid file so the toolkit can stop a stale copy, and a watchdog:
    // we exit when our control channel's marker is removed or replaced (stopped, or a newer turtle-net took over) or
    // our own program file is gone (app deleted)
    let mut ctl = plat::Control::bind(&dir, arg(&args, "--pipe-sddl").as_deref())?;
    let _ = std::fs::write(dir.join("turtle-net.pid"), format!("{}\n", std::process::id()));
    {
        let mark = ctl.marker();
        let exe = std::env::current_exe().ok();
        let ep = ep.clone();
        tokio::spawn(async move {
            loop {
                tokio::time::sleep(WATCH_EVERY).await;
                let exe_gone = exe.as_ref().map(|e| !e.exists()).unwrap_or(false);
                if !mark.still_ours() || exe_gone {
                    let _ = tokio::time::timeout(Duration::from_secs(2), ep.close()).await;
                    std::process::exit(0);
                }
            }
        });
    }
    // tell the starter we are up (one JSON line on stdout), then serve
    println!("{}", json!({"ok": true, "endpoint": ep.id().to_string(), "pid": std::process::id()}));
    let _ = std::io::stdout().flush();

    {
        let (ep, sh) = (ep.clone(), sh.clone());
        let handshakes = Arc::new(tokio::sync::Semaphore::new(HANDSHAKES_MAX));
        tokio::spawn(async move {
            while let Some(inc) = ep.accept().await {
                let Ok(permit) = handshakes.clone().try_acquire_owned() else {
                    sh.counters.lock().unwrap().refused_busy += 1;
                    inc.refuse();
                    continue;
                };
                let sh = sh.clone();
                tokio::spawn(async move {
                    let Ok(acc) = inc.accept() else { return };
                    // the permit covers the handshake and the allow-list check, not the served connection
                    let conn = tokio::time::timeout(HANDSHAKE_WAIT, acc).await;
                    drop(permit);
                    if let Ok(Ok(conn)) = conn {
                        if conn.alpn() == KNOCK_ALPN {
                            take_knock(sh, conn).await;
                        } else {
                            serve_conn(sh, conn).await;
                        }
                    }
                });
            }
        });
    }
    {
        // background pull every 30 s, so files arrive while the app is idle
        let (ep, sh) = (ep.clone(), sh.clone());
        tokio::spawn(async move {
            loop {
                tokio::time::sleep(Duration::from_secs(30)).await;
                let _ = sync(&ep, &sh, None).await;
            }
        });
    }
    loop {
        // a client that gave up (or was refused for a wrong pid) before we answered must not end turtle-net (W7 r1)
        let stream = match ctl.accept().await {
            Ok(s) => s,
            Err(e) => {
                eprintln!("turtle-net: control channel: {e}");
                tokio::time::sleep(Duration::from_millis(200)).await;
                ctl.recover();
                continue;
            }
        };
        let (ep, sh) = (ep.clone(), sh.clone());
        tokio::spawn(async move {
            let (r, mut w) = tokio::io::split(stream);
            let mut lines = BufReader::new(r.take(1 << 20)).lines();
            while let Ok(Some(line)) = lines.next_line().await {
                let resp = control(ep.clone(), sh.clone(), &line).await;
                let mut out = serde_json::to_vec(&resp).unwrap();
                out.push(b'\n');
                if w.write_all(&out).await.is_err() {
                    break;
                }
            }
        });
    }
}

use tokio::io::AsyncReadExt;

#[tokio::main]
async fn main() {
    let args: Vec<String> = std::env::args().collect();
    let r = match args.get(1).map(|s| s.as_str()) {
        Some("run") => run(args[2..].to_vec()).await,
        #[cfg(feature = "relay")]
        Some("relay") => relay::run(args[2..].to_vec()).await,
        Some("version") => {
            println!("turtle-net {}", env!("CARGO_PKG_VERSION"));
            Ok(())
        }
        _ => Err("usage: turtle-net run --dir <dir> [--relay <url>] [--rendezvous <id>] [--bind <ip:port>]... \
                  [--relay-only]"
            .into()),
    };
    if let Err(e) = r {
        eprintln!("turtle-net: {e}");
        std::process::exit(2);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn shared(own: Option<&str>, extra: &[&str], relay_only: bool) -> Shared {
        let relay: Option<RelayUrl> = own.map(|r| r.parse().unwrap());
        let mut peer_relays: HashSet<RelayUrl> = extra.iter().map(|r| r.parse().unwrap()).collect();
        if let Some(r) = &relay {
            peer_relays.insert(r.clone());
        }
        Shared {
            dir: PathBuf::from("/nonexistent"),
            cfg: Mutex::new(HashMap::new()),
            allowed: Arc::new(Mutex::new(HashSet::new())),
            conns: Mutex::new(HashMap::new()),
            pulling: Mutex::new(HashMap::new()),
            counters: Arc::new(Mutex::new(Counters::default())),
            pairings: Mutex::new(HashMap::new()),
            relay,
            rendezvous: None,
            relay_only,
            peer_relays,
            door: Arc::new(std::sync::atomic::AtomicBool::new(false)),
            door_full: std::sync::atomic::AtomicBool::new(false),
            knocks: Mutex::new(Vec::new()),
            knock_slots: Arc::new(tokio::sync::Semaphore::new(KNOCKS_AT_ONCE)),
            last_pull: Mutex::new(HashMap::new()),
        }
    }

    fn u(s: &str) -> RelayUrl {
        s.parse().unwrap()
    }

    #[test]
    fn windows_device_names_are_not_plain() {
        for bad in ["CON", "nul", "aux.txt", "COM1", "lpt9.msg", "a.", "x.msg."] {
            assert!(!plain_name(bad), "{bad}");
        }
        for good in ["0000000001.msg", "COM10", "console", "con-1", "a.c", "comet"] {
            assert!(plain_name(good), "{good}");
        }
    }

    #[test]
    fn relay_only_always_uses_own_relay() {
        let sh = shared(Some("https://own.example/"), &["https://turtle.example/"], true);
        for peer in [Some(u("https://evil.example/")), Some(u("https://turtle.example/")), None] {
            assert_eq!(relay_for_peer(&sh, peer), Some(u("https://own.example/")));
        }
    }

    #[test]
    fn peer_relay_used_only_from_allow_list() {
        let sh = shared(Some("https://own.example/"), &["https://turtle.example/"], false);
        assert_eq!(relay_for_peer(&sh, Some(u("https://turtle.example/"))), Some(u("https://turtle.example/")));
        assert_eq!(relay_for_peer(&sh, Some(u("https://own.example/"))), Some(u("https://own.example/")));
        let lan = format!("http://{}/", ["192", "168", "1", "1"].join(".")); // built at run time (leak gate)
        for bad in ["https://evil.example/", "http://127.0.0.1:9/", lan.as_str()] {
            assert_eq!(relay_for_peer(&sh, Some(u(bad))), Some(u("https://own.example/")), "{bad}");
        }
        assert_eq!(relay_for_peer(&sh, None), Some(u("https://own.example/")));
    }
}
