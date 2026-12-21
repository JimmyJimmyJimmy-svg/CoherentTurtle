//! Pairing by code (the magic-wormhole design): `472-amber-falcon` (nameplates up to 4 digits since 0.1.7).
//!
//! The nameplate (472) is handed out by the rendezvous and locates a slot there; it is single use (a wrong guess
//! burns it). The two words are made on the inviter's machine and never leave either machine: with the nameplate
//! they are the SPAKE2 password. Each side then sends its card (made and checked by the toolkit, opaque here)
//! encrypted under a key derived from the SPAKE2 result; a wrong code fails to decrypt on both sides. The
//! rendezvous only ever sees the SPAKE2 messages and ciphertext.
use std::{sync::Arc, time::Duration};

use chacha20poly1305::{
    aead::{Aead, KeyInit, Payload},
    ChaCha20Poly1305, Key, Nonce,
};
use hkdf::Hkdf;
use iroh::{Endpoint, EndpointAddr, TransportAddr};
use serde_json::{json, Value};
use sha2::Sha256;
use spake2::{Ed25519Group, Identity, Password, Spake2};

use crate::{
    wire::{close_send, read_frame, read_line, write_frame, write_line},
    Shared,
};

pub const PAIR_ALPN: &[u8] = b"turtle-net/pair/1";
pub const SLOT_LIFE: Duration = Duration::from_secs(600);
pub const CARD_MAX: usize = 160 * 1024;
const JOIN_WAIT: Duration = Duration::from_secs(60);

fn words() -> &'static [&'static str; 2048] {
    bip39::Language::English.word_list()
}

/// "472-amber-falcon" -> (472, normalised code); else None.
pub fn parse_code(code: &str) -> Option<(u16, String)> {
    let c = code.trim().to_ascii_lowercase();
    let parts: Vec<&str> = c.split('-').collect();
    if parts.len() != 3 {
        return None;
    }
    let np: u16 = parts[0].parse().ok()?;
    // 1..=9999 since 0.1.7 (larger nameplate space, F3); codes from 0.1.6.x turtles have 1..=999
    if !(1..=9999).contains(&np) || !words().contains(&parts[1]) || !words().contains(&parts[2]) {
        return None;
    }
    Some((np, format!("{np}-{}-{}", parts[1], parts[2])))
}

fn keys(k: &[u8]) -> ([u8; 32], [u8; 32]) {
    let hk = Hkdf::<Sha256>::new(Some(b"turtle-pair-v1"), k);
    let (mut a, mut b) = ([0u8; 32], [0u8; 32]);
    hk.expand(b"inviter card", &mut a).unwrap();
    hk.expand(b"joiner card", &mut b).unwrap();
    (a, b)
}

async fn pake(
    inviter: bool,
    code: &str,
    card: &[u8],
    send: &mut iroh::endpoint::SendStream,
    recv: &mut iroh::endpoint::RecvStream,
) -> Result<Value, String> {
    let pw = format!("turtle-pair-v1|{code}");
    let (s, msg) = Spake2::<Ed25519Group>::start_symmetric(&Password::new(pw.as_bytes()), &Identity::new(b"turtle"));
    write_frame(send, &msg).await?;
    let peer = read_frame(recv, 256).await?;
    let k = s.finish(&peer).map_err(|_| "pairing failed".to_string())?;
    let (ki, kj) = keys(&k);
    let (mine, theirs) = if inviter { (ki, kj) } else { (kj, ki) };
    let aad: &[u8] = b"turtle-pair-v1 card";
    let ct = ChaCha20Poly1305::new(Key::from_slice(&mine))
        .encrypt(Nonce::from_slice(&[0u8; 12]), Payload { msg: card, aad })
        .map_err(|_| "encrypt failed".to_string())?;
    write_frame(send, &ct).await?;
    let _ = send.finish();
    let pct = read_frame(recv, CARD_MAX + 16).await;
    close_send(send).await;
    let pct = pct?;
    let plain = ChaCha20Poly1305::new(Key::from_slice(&theirs))
        .decrypt(Nonce::from_slice(&[0u8; 12]), Payload { msg: &pct, aad })
        .map_err(|_| "the code does not match; ask for a new code".to_string())?;
    serde_json::from_slice(&plain).map_err(|_| "the other turtle sent a damaged card".to_string())
}

fn card_bytes(card: &Value) -> Result<Vec<u8>, String> {
    let b = serde_json::to_vec(card).map_err(|e| e.to_string())?;
    if card.is_null() || b.len() > CARD_MAX {
        return Err("card missing or too big".into());
    }
    Ok(b)
}

async fn dial_rendezvous(ep: &Endpoint, sh: &Shared) -> Result<iroh::endpoint::Connection, String> {
    let (Some(id), Some(relay)) = (sh.rendezvous, sh.relay.clone()) else {
        return Err("no pairing service is set (relay and rendezvous)".into());
    };
    let addr = EndpointAddr::from_parts(id, [TransportAddr::Relay(relay)]);
    tokio::time::timeout(Duration::from_secs(20), ep.connect(addr, PAIR_ALPN))
        .await
        .map_err(|_| "the pairing service does not answer".to_string())?
        .map_err(|e| format!("the pairing service does not answer ({e})"))
}

pub async fn open(ep: Endpoint, sh: Arc<Shared>, card: Value) -> Value {
    let card = match card_bytes(&card) {
        Ok(c) => c,
        Err(e) => return json!({"error": e}),
    };
    let conn = match dial_rendezvous(&ep, &sh).await {
        Ok(c) => c,
        Err(e) => return json!({"error": e}),
    };
    let r: Result<(String, _, _), String> = async {
        let (mut send, mut recv) = conn.open_bi().await.map_err(|e| e.to_string())?;
        // "v":2 asks for a 1..=9999 nameplate (F3); old relays ignore it and hand out <=999
        write_line(&mut send, &json!({"op": "open", "v": 2})).await?;
        let v = read_line(&mut recv, 512).await?;
        let np = v.get("nameplate").and_then(|n| n.as_u64()).ok_or_else(|| {
            v.get("error").and_then(|e| e.as_str()).unwrap_or("the pairing service refused").to_string()
        })?;
        let w = words();
        let code = format!("{np}-{}-{}", w[rand::random::<usize>() % 2048], w[rand::random::<usize>() % 2048]);
        Ok((code, send, recv))
    }
    .await;
    let (code, mut send, mut recv) = match r {
        Ok(x) => x,
        Err(e) => return json!({"error": e}),
    };
    sh.pairings.lock().unwrap().insert(code.clone(), json!({"state": "waiting"}));
    let (sh2, code2) = (sh.clone(), code.clone());
    tokio::spawn(async move {
        let _keep = conn;
        let res = tokio::time::timeout(SLOT_LIFE, async {
            let v = read_line(&mut recv, 512).await?;
            if v.get("peer").and_then(|p| p.as_str()) != Some("joined") {
                return Err("the pairing service closed the slot".to_string());
            }
            pake(true, &code2, &card, &mut send, &mut recv).await
        })
        .await
        .unwrap_or_else(|_| Err("the code expired".into()));
        let st = match res {
            Ok(peer) => json!({"state": "done", "peer_card": peer}),
            Err(e) => json!({"state": "failed", "why": e}),
        };
        sh2.pairings.lock().unwrap().insert(code2, st);
    });
    json!({"ok": true, "code": code, "expires_in": SLOT_LIFE.as_secs()})
}

pub async fn join(ep: Endpoint, sh: Arc<Shared>, code: &str, card: Value) -> Value {
    let Some((np, code)) = parse_code(code) else {
        return json!({"error": "that is not a pairing code (it looks like 472-amber-falcon)"});
    };
    let card = match card_bytes(&card) {
        Ok(c) => c,
        Err(e) => return json!({"error": e}),
    };
    let r = tokio::time::timeout(JOIN_WAIT, async {
        let conn = dial_rendezvous(&ep, &sh).await?;
        let (mut send, mut recv) = conn.open_bi().await.map_err(|e| e.to_string())?;
        write_line(&mut send, &json!({"op": "claim", "nameplate": np})).await?;
        let v = read_line(&mut recv, 512).await?;
        if v.get("ok").and_then(|o| o.as_bool()) != Some(true) {
            return Err("no one is waiting with that code (it may be used up or expired)".to_string());
        }
        let peer = pake(false, &code, &card, &mut send, &mut recv).await;
        drop(conn);
        peer
    })
    .await
    .unwrap_or_else(|_| Err("pairing took too long".into()));
    match r {
        Ok(peer) => json!({"ok": true, "peer_card": peer}),
        Err(e) => json!({"error": e}),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn four_digit_nameplates_parse() {
        // F3 (0.1.7): new relays hand out 1..=9999; 0.1.6.x codes (1..=999) still parse
        assert_eq!(parse_code("4721-Abandon-ability").map(|c| c.0), Some(4721));
        assert_eq!(parse_code("9999-abandon-ability").map(|c| c.0), Some(9999));
        assert_eq!(parse_code("472-abandon-ability").map(|c| c.1), Some("472-abandon-ability".into()));
        for bad in ["0-abandon-ability", "10000-abandon-ability", "472-abandon", "472-abandon-xyzzy"] {
            assert_eq!(parse_code(bad), None, "{bad}");
        }
    }
}
