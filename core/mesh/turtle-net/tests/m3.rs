//! 0.1.7 M3 review findings, end to end against the built binary: a relay + rendezvous (`turtle-net relay`) and
//! turtles (`turtle-net run`) on loopback, driven by iroh endpoints made here. Everything binds 127.0.0.1.
//!   F3  nameplate space and claim weighting    F9  cap on incoming handshakes
//!   F12 rendezvous read timeout                C9  one pull per peer at a time
//! Each test failed on the 0.1.6.1 code (recorded in the 0.1.7 M3 report) and passes now.
// Unix control socket only; on Windows the same paths run through net.py's pipe client (tests/runtime/test_mesh3.py).
#![cfg(unix)]
#![cfg(feature = "relay")]

use std::{
    collections::HashMap,
    io::{BufRead, BufReader, Write},
    net::SocketAddr,
    os::unix::net::UnixStream,
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::{Arc, Mutex},
    time::Duration,
};

use iroh::{
    endpoint::{presets, Connection, RecvStream, SendStream},
    Endpoint, EndpointAddr, EndpointId, RelayMode, RelayUrl, TransportAddr,
};
use serde_json::{json, Value};

const BIN: &str = env!("CARGO_BIN_EXE_turtle-net");
const PAIR_ALPN: &[u8] = b"turtle-net/pair/1";
const SYNC_ALPN: &[u8] = b"turtle-net/sync/1";

struct Proc(Child);
impl Drop for Proc {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

fn tmpdir(name: &str) -> PathBuf {
    let d = std::env::temp_dir().join(format!("turtle-net-m3-{}-{name}-{:08x}", std::process::id(), rand::random::<u32>()));
    std::fs::create_dir_all(&d).unwrap();
    d
}

fn first_line(c: &mut Child) -> Value {
    let mut line = String::new();
    BufReader::new(c.stdout.as_mut().unwrap()).read_line(&mut line).unwrap();
    serde_json::from_str(&line).unwrap_or_else(|_| panic!("bad start line {line:?}"))
}

/// A relay + rendezvous on loopback: (process, relay url, rendezvous id).
fn relay(extra: &[&str]) -> (Proc, RelayUrl, EndpointId) {
    let key = tmpdir("relay");
    let mut c = Command::new(BIN)
        .args(["relay", "--http", "127.0.0.1:0", "--bind", "127.0.0.1:0", "--key"])
        .arg(&key)
        .args(extra)
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    let up = first_line(&mut c);
    (Proc(c), up["relay"].as_str().unwrap().parse().unwrap(), up["rendezvous"].as_str().unwrap().parse().unwrap())
}

/// A turtle (`turtle-net run`): (process, its dir, its endpoint id).
fn turtle(args: &[&str]) -> (Proc, PathBuf, EndpointId) {
    let dir = tmpdir("turtle");
    let mut c = Command::new(BIN).args(["run", "--dir"]).arg(&dir).args(args).stdout(Stdio::piped()).spawn().unwrap();
    let up = first_line(&mut c);
    (Proc(c), dir.clone(), up["endpoint"].as_str().unwrap().parse().unwrap())
}

fn ctl(dir: &Path, req: Value) -> Value {
    let mut s = UnixStream::connect(dir.join("ctl.sock")).unwrap();
    s.set_read_timeout(Some(Duration::from_secs(90))).unwrap();
    s.write_all(format!("{req}\n").as_bytes()).unwrap();
    let mut line = String::new();
    BufReader::new(s).read_line(&mut line).unwrap();
    serde_json::from_str(&line).unwrap()
}

async fn endpoint(relay: Option<&RelayUrl>, alpns: Vec<Vec<u8>>) -> Endpoint {
    let mode = match relay {
        Some(r) => RelayMode::custom([r.clone()]),
        None => RelayMode::Disabled,
    };
    Endpoint::builder(presets::Minimal)
        .alpns(alpns)
        .relay_mode(mode)
        .clear_ip_transports()
        .bind_addr("127.0.0.1:0".parse::<SocketAddr>().unwrap())
        .unwrap()
        .bind()
        .await
        .unwrap()
}

async fn read_line(r: &mut RecvStream) -> Value {
    let mut buf = Vec::new();
    let mut b = [0u8; 1];
    while let Ok(Some(1)) = r.read(&mut b).await {
        if b[0] == b'\n' {
            return serde_json::from_slice(&buf).unwrap();
        }
        buf.push(b[0]);
    }
    json!({"closed": true})
}

/// One rendezvous request on a fresh connection; the connection stays open while the caller holds it.
async fn rv(ep: &Endpoint, url: &RelayUrl, id: EndpointId, req: Value) -> (Connection, SendStream, RecvStream, Value) {
    let addr = EndpointAddr::from_parts(id, [TransportAddr::Relay(url.clone())]);
    let conn = tokio::time::timeout(Duration::from_secs(20), ep.connect(addr, PAIR_ALPN)).await.unwrap().unwrap();
    let (mut send, mut recv) = conn.open_bi().await.unwrap();
    send.write_all(format!("{req}\n").as_bytes()).await.unwrap();
    let v = read_line(&mut recv).await;
    (conn, send, recv, v)
}

// ------------------------------------------------------------------ F3

#[tokio::test(flavor = "multi_thread")]
async fn f3_v2_open_gets_four_digit_nameplates_and_plain_open_keeps_three() {
    let (_r, url, id) = relay(&[]);
    let mut keep = Vec::new();
    let mut eps = Vec::new();
    let (mut v2, mut v1) = (Vec::new(), Vec::new());
    for i in 0..9 {
        let ep = endpoint(Some(&url), vec![]).await;
        for _ in 0..3 {
            // 3 waiting codes per endpoint is the rendezvous limit
            let req = if i < 7 { json!({"op": "open", "v": 2}) } else { json!({"op": "open"}) };
            let (c, s, r, v) = rv(&ep, &url, id, req).await;
            let np = v["nameplate"].as_u64().unwrap_or_else(|| panic!("no nameplate: {v}"));
            if i < 7 { v2.push(np) } else { v1.push(np) }
            keep.push((c, s, r));
        }
        eps.push(ep);
    }
    eprintln!("v2 nameplates {v2:?}\nv1 nameplates {v1:?}");
    assert!(v1.iter().all(|n| (1..=999).contains(n)), "plain open must stay 1..=999 (0.1.6.x codes): {v1:?}");
    assert!(v2.iter().all(|n| (1..=9999).contains(n)), "{v2:?}");
    // 21 draws from 1..=9999 all below 1000: chance 1e-21
    assert!(v2.iter().any(|n| *n > 999), "v2 open must use the 1..=9999 space: {v2:?}");
}

#[tokio::test(flavor = "multi_thread")]
async fn f3_failed_claims_weigh_heavily_and_cannot_use_up_a_waiting_code() {
    let (_r, url, id) = relay(&[]);
    let opener = endpoint(Some(&url), vec![]).await;
    let (_oc, _os, mut orecv, v) = rv(&opener, &url, id, json!({"op": "open"})).await;
    let np = v["nameplate"].as_u64().unwrap();
    // a scanner (one endpoint id) guesses empty nameplates, then hits the waiting one
    let scanner = endpoint(Some(&url), vec![]).await;
    let mut answers = Vec::new();
    let guesses: Vec<u64> = (1..=999u64).filter(|n| *n != np).take(3).collect();
    for n in guesses {
        answers.push(rv(&scanner, &url, id, json!({"op": "claim", "nameplate": n})).await.3);
    }
    let (_c, _s, _r, hit) = rv(&scanner, &url, id, json!({"op": "claim", "nameplate": np})).await;
    eprintln!("misses {answers:?} then hit {hit}");
    assert!(answers.iter().all(|a| a.get("error").is_some()), "{answers:?}");
    assert!(hit.get("ok").is_none(), "after 3 empty guesses this id must be refused, but it used up code {np}: {hit}");
    // the code survived: the real joiner (another id) still gets it
    let joiner = endpoint(Some(&url), vec![]).await;
    let (_jc, _js, _jr, ok) = rv(&joiner, &url, id, json!({"op": "claim", "nameplate": np})).await;
    assert_eq!(ok, json!({"ok": true}));
    assert_eq!(read_line(&mut orecv).await, json!({"peer": "joined"}));
    // an honest joiner that mistyped twice still gets in
    let (_oc2, _os2, _or2, v2) = rv(&opener, &url, id, json!({"op": "open"})).await;
    let np2 = v2["nameplate"].as_u64().unwrap();
    let typo = endpoint(Some(&url), vec![]).await;
    for n in (1..=999u64).filter(|n| *n != np2 && *n != np).take(2) {
        rv(&typo, &url, id, json!({"op": "claim", "nameplate": n})).await;
    }
    assert_eq!(rv(&typo, &url, id, json!({"op": "claim", "nameplate": np2})).await.3, json!({"ok": true}));
}

// ------------------------------------------------------------------ F12

#[tokio::test(flavor = "multi_thread")]
async fn f12_rendezvous_closes_silent_connections() {
    let (_r, url, id) = relay(&[]);
    let ep = endpoint(Some(&url), vec![]).await;
    let addr = EndpointAddr::from_parts(id, [TransportAddr::Relay(url.clone())]);
    // one connection sends half a request line and stops; another opens no stream at all
    let half = ep.connect(addr.clone(), PAIR_ALPN).await.unwrap();
    let (mut send, _recv) = half.open_bi().await.unwrap();
    send.write_all(b"{\"op\":").await.unwrap();
    let silent = ep.connect(addr, PAIR_ALPN).await.unwrap();
    let t = std::time::Instant::now();
    let a = tokio::time::timeout(Duration::from_secs(25), half.closed()).await;
    let b = tokio::time::timeout(Duration::from_secs(25).saturating_sub(t.elapsed()), silent.closed()).await;
    eprintln!("half-line closed: {}, silent closed: {}, after {:?}", a.is_ok(), b.is_ok(), t.elapsed());
    assert!(a.is_ok(), "a connection that never finishes its request line must be closed by the rendezvous");
    assert!(b.is_ok(), "a connection that never opens a stream must be closed by the rendezvous");
}

// ------------------------------------------------------------------ C9

#[tokio::test(flavor = "multi_thread")]
async fn c9_one_pull_per_peer_at_a_time() {
    let (_r, url, _id) = relay(&[]);
    // the peer serves 3 files, each get answered after 1.5 s, and counts the gets per path
    let peer = endpoint(Some(&url), vec![SYNC_ALPN.to_vec()]).await;
    let gets: Arc<Mutex<HashMap<String, u32>>> = Arc::default();
    {
        let (peer, gets) = (peer.clone(), gets.clone());
        tokio::spawn(async move {
            while let Some(inc) = peer.accept().await {
                let gets = gets.clone();
                tokio::spawn(async move {
                    let Ok(conn) = inc.await else { return };
                    while let Ok((mut send, mut recv)) = conn.accept_bi().await {
                        let gets = gets.clone();
                        tokio::spawn(async move {
                            let req: Value = serde_json::from_slice(&recv.read_to_end(4096).await.unwrap()).unwrap();
                            let out = match req["op"].as_str() {
                                Some("list") => {
                                    json!({"files": [["out/p/a.msg", 5], ["out/p/b.msg", 5], ["out/p/c.msg", 5]]})
                                        .to_string()
                                        .into_bytes()
                                }
                                Some("get") => {
                                    *gets.lock().unwrap().entry(req["path"].as_str().unwrap().into()).or_insert(0) += 1;
                                    tokio::time::sleep(Duration::from_millis(1500)).await;
                                    b"hello".to_vec()
                                }
                                _ => br#"{"error":"not linked for this project"}"#.to_vec(),
                            };
                            let _ = send.write_all(&out).await;
                            let _ = send.finish();
                        });
                    }
                });
            }
        });
    }
    let (_t, dir, _me) = turtle(&["--relay", url.as_str(), "--relay-only"]);
    let tag = "0123456789abcdef0123";
    let cfg = json!({"op": "config", "tags": {tag: {"serve": ["out/me/"],
                     "peers": {peer.id().to_string(): {"accept": ["out/p/"], "relay": null}}}}});
    assert_eq!(ctl(&dir, cfg)["ok"], json!(true));
    // the app's sync and a second sync (as the 30 s background pull would) at the same time
    let (d1, d2) = (dir.clone(), dir.clone());
    let a = std::thread::spawn(move || ctl(&d1, json!({"op": "sync"})));
    std::thread::sleep(Duration::from_millis(50));
    let b = std::thread::spawn(move || ctl(&d2, json!({"op": "sync"})));
    let (ra, rb) = (a.join().unwrap(), b.join().unwrap());
    let gets = gets.lock().unwrap().clone();
    eprintln!("sync a {ra}\nsync b {rb}\ngets per file {gets:?}");
    for f in ["a", "b", "c"] {
        assert!(dir.join(format!("turtle-project/{tag}/out/p/{f}.msg")).exists(), "{f} not pulled");
    }
    assert!(gets.values().all(|n| *n == 1), "each file must be fetched (and charged) once: {gets:?}");
}

// ------------------------------------------------------------------ F9

/// A UDP middlebox that passes a client's packets to the turtle and drops every answer, so the handshake never
/// completes; it records the size of each answer the turtle sent.
async fn black_hole(to: SocketAddr) -> (SocketAddr, Arc<Mutex<Vec<usize>>>) {
    let front = tokio::net::UdpSocket::bind("127.0.0.1:0").await.unwrap();
    let back = tokio::net::UdpSocket::bind("127.0.0.1:0").await.unwrap();
    back.connect(to).await.unwrap();
    let addr = front.local_addr().unwrap();
    let seen: Arc<Mutex<Vec<usize>>> = Arc::default();
    let seen2 = seen.clone();
    tokio::spawn(async move {
        let mut b1 = vec![0u8; 65536];
        let mut b2 = vec![0u8; 65536];
        loop {
            tokio::select! {
                r = front.recv_from(&mut b1) => { if let Ok((n, _)) = r { let _ = back.send(&b1[..n]).await; } }
                r = back.recv(&mut b2) => { if let Ok(n) = r { seen2.lock().unwrap().push(n); } }
            }
        }
    });
    (addr, seen)
}

#[tokio::test(flavor = "multi_thread")]
async fn f9_incoming_handshakes_are_capped() {
    let (_r, url, _id) = relay(&[]);
    let (_t, dir, mac) = turtle(&["--relay", url.as_str(), "--bind", "127.0.0.1:0"]);
    let st = ctl(&dir, json!({"op": "status"}));
    let port: SocketAddr = st["bound"][0].as_str().unwrap().parse().unwrap();
    const N: usize = 40;
    let mut holes = Vec::new();
    let mut eps = Vec::new();
    for _ in 0..N {
        let (front, seen) = black_hole(port).await;
        let ep = endpoint(None, vec![]).await;
        let e2 = ep.clone();
        tokio::spawn(async move {
            let _ = tokio::time::timeout(
                Duration::from_secs(8),
                e2.connect(EndpointAddr::from_parts(mac, [TransportAddr::Ip(front)]), SYNC_ALPN),
            )
            .await;
        });
        holes.push(seen);
        eps.push(ep);
    }
    tokio::time::sleep(Duration::from_secs(4)).await;
    // a handshake the turtle took on sends its certificate flight (>= 1000 bytes); a refused one gets a short close
    let sizes: Vec<Vec<usize>> = holes.iter().map(|s| s.lock().unwrap().clone()).collect();
    let started = sizes.iter().filter(|v| v.iter().any(|n| *n >= 1000)).count();
    let st = ctl(&dir, json!({"op": "status"}));
    eprintln!("{started} of {N} stalled handshakes taken on; status {st}\nanswer sizes {sizes:?}");
    assert!(started > 0, "positive control: some handshakes must reach the turtle");
    assert!(started <= 16, "at most 16 incoming handshakes may run at once, {started} did");
}

/// F9 evidence (not a pass/fail gate: there is no fix for it in turtle-net): a stranger dials the turtle through the
/// relay with a direct address of its own. Does the turtle send probes to the address the stranger reports (QUIC NAT
/// traversal REACH_OUT) before the allow-list refuses it? Run with --ignored --nocapture; it prints the stranger's
/// frame counters. path_challenge received > 0 means the turtle probed the stranger-reported address.
#[tokio::test(flavor = "multi_thread")]
#[ignore]
async fn f9_evidence_stranger_reported_address_is_probed() {
    let (_r, url, _id) = relay(&[]);
    let (_t, dir, mac) = turtle(&["--relay", url.as_str(), "--bind", "127.0.0.1:0"]);
    for round in 0..11 {
        let stranger = endpoint(Some(&url), vec![]).await;
        if round == 10 {
            // positive control: the same dial from a linked peer (on the allow-list), so 0 probes above means
            // "not probed in time", not "probing never happens on loopback"
            let tag = "0123456789abcdef0123";
            ctl(&dir, json!({"op": "config", "tags": {tag: {"serve": ["out/me/"],
                "peers": {stranger.id().to_string(): {"accept": ["out/p/"], "relay": null}}}}}));
        }
        let conn = tokio::time::timeout(
            Duration::from_secs(20),
            stranger.connect(EndpointAddr::from_parts(mac, [TransportAddr::Relay(url.clone())]), SYNC_ALPN),
        )
        .await
        .unwrap();
        match conn {
            Ok(c) => {
                let why = tokio::time::timeout(Duration::from_secs(if round == 10 { 4 } else { 10 }), c.closed()).await;
                let s = c.stats();
                eprintln!(
                    "round {round}: stranger {} bound {:?}; closed {:?}\n  tx reach_out {} add_address {} | rx add_address {} \
                     path_challenge {} path_response {} | udp_rx datagrams {}",
                    stranger.id(), stranger.bound_sockets(), why.ok(), s.frame_tx.reach_out, s.frame_tx.add_address,
                    s.frame_rx.add_address, s.frame_rx.path_challenge, s.frame_rx.path_response, s.udp_rx.datagrams
                );
            }
            Err(e) => eprintln!("round {round}: connect error {e}"),
        }
        stranger.close().await;
    }
    eprintln!("turtle status {}", ctl(&dir, json!({"op": "status"})));
}
