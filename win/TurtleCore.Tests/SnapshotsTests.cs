using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using TurtleCore;

/// W6b-2b unit tests: Snapshots + password (a port of mac/Tests/TurtleCoreTests/DNATests.swift, plus the Windows
/// model flows on a sample toolkit). `check(ok, what)` records a pass or a failure; `root` is the repository root.
static class SnapshotsTests
{
    const string Sentence = "I understand that if I lose this password my turtle cannot be recovered";
    static readonly string Box = string.Concat(Enumerable.Repeat("ab", 32));
    static readonly string Sign = string.Concat(Enumerable.Repeat("0f", 32));

    static readonly string SampleJson = """
    {"v": 1, "dna": {"org_id": "a1b2c3", "snapshots": [
        {"id": "000003-20261224T104200Z", "seq": 3, "created_at": "2026-12-24T10:42:00Z", "reason": "manual",
         "files": 48, "bytes": 90210, "skipped": 0, "lock": "password", "size": 31000},
        {"id": "000002-20261224T090000Z", "damaged": true},
        {"id": "000001-20261223T080000Z", "seq": 1, "created_at": "2026-12-23T08:00:00Z", "reason": "auto",
         "files": 1, "bytes": 100, "skipped": 0, "lock": "keychain", "size": 900},
        {"seq": 9}],
      "password": true, "moved": {"at": "2026-12-24T11:00:00Z", "export_sha256": "ab", "seq": 4}, "seq": 4,
      "last_at": 1766572920.5, "keys": "app", "imported": null,
      "sentence": "I understand that if I lose this password my turtle cannot be recovered", "warning": "If you lose this password, nobody can open it.",
      "undo_sentence": "This turtle did not move to another Mac", "keep": 10}}
    """;

    static Dna? DnaOf(string json) => Dna.From(AppState.Decode(json).Dna);
    static CommandResult Res(int code, string o, string err = "", bool timedOut = false) => new(code, o, err, timedOut);
    static readonly Clocks Utc = new(TimeZoneInfo.Utc, false);

    public static void Run(Action<bool, string> check, string root)
    {
        // ---- decoding
        var d = DnaOf(SampleJson)!;
        check(d != null && d.OrgId == "a1b2c3", "dna: org id");
        check(d!.Snapshots.Select(s => s.Id).SequenceEqual(new[] { "000003-20261224T104200Z", "000002-20261224T090000Z", "000001-20261223T080000Z" }),
              "dna: a row without an id is left out");
        check(d.Snapshots[0].NeedsPassword && !d.Snapshots[2].NeedsPassword, "dna: lock password / keychain");
        check(d.Snapshots[1].Damaged && !d.Snapshots[0].Damaged && d.Snapshots[0].Files == 48, "dna: damaged, files");
        check(d.Password && d.Moved && d.MovedAt == "2026-12-24T11:00:00Z" && d.Sentence == Sentence && d.Keep == 10
              && d.UndoSentence == "This turtle did not move to another Mac" && d.Seq == 4 && d.LastAt == 1766572920.5, "dna: the rest of the contract");
        check(DnaOf("""{"v": 1, "dna": null}""") == null && DnaOf("""{"v": 1}""") == null, "dna: null or missing = not readable");
        var odd = DnaOf("""{"v": 1, "dna": "broken"}""");
        check(odd != null && odd.OrgId == null && odd.Snapshots.Count == 0, "dna: not an object = empty, no turtle id");
        var fresh = DnaOf("""{"dna": {"org_id": "x", "snapshots": [], "password": false, "moved": null, "keys": "app", "sentence": "s", "warning": "w", "undo_sentence": "u"}}""")!;
        check(!fresh.Moved && fresh.Seq == null && fresh.Keep == null && !fresh.Password, "dna: a toolkit with no snapshots yet");
        var bad = DnaOf("""{"dna": {"org_id": "x", "snapshots": "no", "password": "yes", "moved": 3, "seq": 2.5, "held": ["a", 3]}}""")!;
        check(bad.OrgId == "x" && bad.Snapshots.Count == 0 && !bad.Password && !bad.Moved && bad.Seq == null && bad.Held.Count == 0,
              "dna: an odd field never breaks the whole object");
        var lone = DnaOf("""{"dna": {"org_id": "x", "snapshots": [{"id": "000001-20261223T080000Z", "reason": "\ud800"}]}}""")!;
        check(lone.Snapshots.Count == 1, "dna: a lone UTF-16 half does not lose the list");

        // ---- keys
        var k = DnaKeys.Of(Box, Sign, 7)!;
        check(k != null && DnaKeys.Decode(k.Value()) == k, "keys: value round trip");
        var vo = JsonNode.Parse(Encoding.UTF8.GetString(k!.Value()))!.AsObject();
        check(vo.Select(x => x.Key).SequenceEqual(new[] { "box", "seq", "sign" }), "keys: value has box, seq, sign (sorted)");
        check(DnaKeys.Of(Box.ToUpperInvariant(), Sign) == null && DnaKeys.Of(Box[..^1], Sign) == null, "keys: lower-case 64 hex only");
        check(DnaKeys.Decode(Encoding.UTF8.GetBytes("{\"box\": 1}")) == null && DnaKeys.Decode(null) == null
              && DnaKeys.Decode(Encoding.UTF8.GetBytes("not json")) == null, "keys: a value that is not whole is none");
        check(DnaKeys.Of(Box, Sign, -3)!.Seq == 0, "keys: seq never below 0");
        var fk = DnaKeys.Fresh(Enumerable.Range(0, 64).Select(i => (byte)i).ToArray(), 2)!;
        check(fk.Box == "000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f" && fk.Sign.StartsWith("2021") && fk.Seq == 2,
              "keys: fresh from 64 bytes");
        check(DnaKeys.Fresh(null) == null && DnaKeys.Fresh(new byte[] { 1, 2, 3 }) == null, "keys: no fresh keys without 64 bytes");

        // seq only goes up
        var k5 = DnaKeys.Of(Box, Sign, 5)!;
        check(DnaRules.SeqToStore(5, new DnaAnswer()) == null && DnaRules.SeqToStore(5, new DnaAnswer { Seq = 4 }) == null
              && DnaRules.SeqToStore(5, new DnaAnswer { Seq = 9 }) == 9, "seq: kept only when higher");
        check(k5.WithSeq(3).Seq == 5 && k5.WithSeq(8).Seq == 8, "seq: WithSeq never lowers");
        var ms = new MemoryKeyStore();
        var now9 = DnaKeyStore.NoteSeq(ms, "o", k5, new DnaAnswer { Seq = 9 });
        check(now9.Seq == 9 && ms.Puts == 1 && DnaKeyStore.Get(ms, "o")!.Seq == 9, "seq: noted with the keys");
        check(DnaKeyStore.NoteSeq(ms, "o", k5, new DnaAnswer()) == k5 && ms.Puts == 1, "seq: nothing carried, nothing written");
        var imp = DnaAnswer.Parse("{\"root\": \"C:/Users/me/Turtle-A\", \"keys\": {\"box\": \"" + Box + "\", \"sign\": \"" + Sign + "\", \"seq\": 12}}")!;
        check(imp.CarriedSeq == 12 && imp.Keys?.Seq == 12, "seq: an import's keys.seq counts");

        // never overwrite when the store did not answer
        check(DnaRules.KeysPlan(null, null).Kind == DnaKeysPlanKind.Unreachable && DnaRules.KeysPlan(null, k).Kind == DnaKeysPlanKind.Unreachable
              && DnaRules.KeysPlan(true, null).Kind == DnaKeysPlanKind.Unreachable && DnaRules.KeysPlan(true, k) == new DnaKeysPlan(DnaKeysPlanKind.Use, k)
              && DnaRules.KeysPlan(false, null).Kind == DnaKeysPlanKind.Make, "keys plan: as the Mac");
        byte[] Sevens() => Enumerable.Repeat((byte)7, 64).ToArray();
        var un = new MemoryKeyStore { Unreachable = true };
        check(DnaKeyStore.Keys(un, "o", 0, Sevens) == null && un.Puts == 0, "keys: unreachable store -> none, nothing written");
        var garbled = new MemoryKeyStore();
        garbled.Put(DnaRules.KeysService, "o", Encoding.UTF8.GetBytes("{\"box\":\"x\"}"));
        check(DnaKeyStore.Keys(garbled, "o", 0, Sevens) == null && garbled.Puts == 1 && garbled.Get(DnaRules.KeysService, "o")!.Length == 11,
              "keys: an item there but unreadable is kept as it is (never replaced)");
        var mk = new MemoryKeyStore();
        var made = DnaKeyStore.Keys(mk, "o", 4, Sevens);
        check(made?.Box == string.Concat(Enumerable.Repeat("07", 32)) && made.Seq == 4 && mk.Puts == 1, "keys: made once and kept");
        check(DnaKeyStore.Keys(mk, "o", 0, Sevens) == made && mk.Puts == 1, "keys: read back the next time, not made again");
        check(DnaKeyStore.Keys(new MemoryKeyStore { Refuses = true }, "o", 0, Sevens) == null, "keys: not kept -> none (never run with keys not kept)");
        check(DnaKeyStore.Keys(new MemoryKeyStore(), "o", 0, () => null) == null, "keys: no random bytes -> none");
        check(DnaKeyStore.Keys(NoKeyStore.Instance, "o") == null, "keys: no store -> none");
        check(!DnaKeyStore.ValidAccount("a/b") && !DnaKeyStore.ValidAccount("") && !DnaKeyStore.ValidAccount("a\nb")
              && DnaKeyStore.ValidAccount("a1b2-c3_d.e") && DnaKeyStore.Keys(new MemoryKeyStore(), "../x", 0, Sevens) == null,
              "keys: an item is named only after a plain turtle id");
        check(DnaKeyStore.RandomBytes() is { Length: 64 } rb && rb.Any(b => b != 0), "keys: 64 random bytes from the system");

        // ---- stdin
        var k3 = DnaKeys.Of(Box, Sign, 3)!;
        var keyLine = Encoding.UTF8.GetString(DnaRules.KeysLine(k3));
        check(keyLine == $"{{\"dna\":{{\"box\":\"{Box}\",\"seq\":3,\"sign\":\"{Sign}\"}}}}\n", "stdin: the keys line, exactly as the Mac writes it");
        check(Encoding.UTF8.GetString(DnaRules.SecretLine(new Dictionary<string, string>())!) == "{}\n", "stdin: no secret = {}");
        var both = Encoding.UTF8.GetString(DnaRules.Input(k3, new Dictionary<string, string> { ["password"] = "p w\"x é" })!);
        var lines = both.Split('\n');
        var sec = JsonNode.Parse(lines[1])!.AsObject();
        check(lines.Length == 3 && lines[0] + "\n" == keyLine && sec.Count == 1 && sec["password"]!.GetValue<string>() == "p w\"x é" && lines[2] == "",
              "stdin: keys, then the secret, one line each");
        var sorted = Encoding.UTF8.GetString(DnaRules.SecretLine(DnaRules.SetSecret("a", "b", "s"))!);
        check(sorted == "{\"confirm\":\"b\",\"password\":\"a\",\"sentence\":\"s\"}\n", "stdin: secret keys sorted");
        check(DnaRules.Input(null, null) == null && Encoding.UTF8.GetString(DnaRules.Input(null, new Dictionary<string, string>())!) == "{}\n"
              && DnaRules.Input(k3, null)!.SequenceEqual(DnaRules.KeysLine(k3)), "stdin: what is sent when");
        check(DnaRules.SecretLine(new Dictionary<string, string> { ["password"] = "a\ud800" }) == null, "stdin: an unwritable password is refused, never sent half");
        check(DnaRules.SecretLine(new Dictionary<string, string> { ["password"] = "a😀" }) != null && DnaRules.WholeText("a😀") && !DnaRules.WholeText("\udc00a"),
              "stdin: a paired UTF-16 character is fine");

        // ---- secrets
        bool Same(Dictionary<string, string> a, params (string, string)[] b) => a.Count == b.Length && b.All(x => a.TryGetValue(x.Item1, out var v) && v == x.Item2);
        check(Same(DnaRules.SetSecret("a", "b", Sentence), ("password", "a"), ("confirm", "b"), ("sentence", Sentence)), "secret: set");
        check(Same(DnaRules.ChangeSecret("o", "a", "a", Sentence), ("old", "o"), ("password", "a"), ("confirm", "a"), ("sentence", Sentence)), "secret: change");
        check(Same(DnaRules.RemoveSecret("o"), ("old", "o")), "secret: remove");
        check(Same(DnaRules.OpenSecret("code", "ABC-DEF"), ("code", "ABC-DEF")) && Same(DnaRules.OpenSecret("password", "pw"), ("password", "pw"))
              && DnaRules.OpenSecret("keychain", null).Count == 0, "secret: open by the lock");

        // ---- arguments (secrets never in arguments)
        var id = "000003-20261224T104200Z";
        check(DnaRules.AutoArgs.SequenceEqual(new[] { "turtle", "dna", "auto", "--keys-stdin" })
              && DnaRules.SnapshotArgs.SequenceEqual(new[] { "turtle", "dna", "snapshot", "--keys-stdin" }), "args: auto, snapshot");
        check(DnaRules.RestoreArgs(id)!.SequenceEqual(new[] { "turtle", "dna", "restore", id, "--keys-stdin", "--secret-stdin" })
              && DnaRules.RestoreArgs(id, true)!.SequenceEqual(new[] { "turtle", "dna", "restore", id, "--older-ok", "--keys-stdin", "--secret-stdin" }),
              "args: restore");
        check(DnaRules.RestoreArgs("--older-ok") == null && DnaRules.RestoreArgs("../x") == null && DnaRules.RestoreArgs("00003-2026") == null
              && DnaRules.RestoreArgs("000003-2026 x") == null && DnaRules.RestoreArgs("０００００３-20261224T104200Z") == null, "args: only a real snapshot id is sent");
        check(DnaRules.PasswordArgs(DnaSecretPurpose.Set).SequenceEqual(new[] { "turtle", "dna", "password", "set", "--keys-stdin", "--secret-stdin" })
              && DnaRules.PasswordArgs(DnaSecretPurpose.Remove).Take(4).SequenceEqual(new[] { "turtle", "dna", "password", "remove" }), "args: password");
        check(DnaRules.PutBackHeldArgs.SequenceEqual(new[] { "turtle", "dna", "held", "--put-back" }), "args: put back held");

        // ---- answers
        var ok = DnaRules.Outcome(Res(0, "warming up\n{\"id\": \"000004-20261224T120000Z\", \"seq\": 4, \"created_at\": \"2026-12-24T12:00:00Z\", \"files\": 50, \"bytes\": 1, \"skipped\": []}\n"));
        check(ok.Kind == DnaOutcomeKind.Ok && ok.Answer?.Id == "000004-20261224T120000Z" && ok.Answer.Seq == 4 && ok.Answer.Files == 50 && ok.Message == null,
              "outcome: an answer after other output");
        var r1 = DnaRules.Outcome(Res(1, """{"error": "a task is running: stop it first, then restore"}"""));
        check(r1 == new DnaOutcome(DnaOutcomeKind.Refused, null, "A task is running: stop it first, then restore"), "outcome: refused in the toolkit's words");
        check(DnaRules.Outcome(Res(4, """{"error": "that is not your password", "wrong_secret": true}""")) == new DnaOutcome(DnaOutcomeKind.WrongSecret, null, "That is not your password"),
              "outcome: wrong password");
        check(DnaRules.Outcome(Res(1, """{"error": "this is an older snapshot (newer snapshots exist): confirm to go back to it"}""")).Kind == DnaOutcomeKind.Older,
              "outcome: an older snapshot");
        check(DnaRules.Outcome(Res(3, "", "[organism] error: turtle dna: snapshots and moves are the person's")) == DnaOutcome.No("Turtle dna: snapshots and moves are the person's"),
              "outcome: a refusal before the JSON");
        check(DnaRules.Outcome(Res(1, "")) == DnaOutcome.No("Turtle didn't respond. Try again in a moment."), "outcome: nothing said");
        check(DnaRules.Outcome(Res(0, "", "", true)) is { Kind: DnaOutcomeKind.Refused } t && t.Message!.Contains("too long"), "outcome: timed out");
        var res = DnaRules.Outcome(Res(0, """{"restored": "000001-20261223T080000Z", "seq": 1, "written": ["tree/CLAUDE.md"], "moved_aside": [], "moved_aside_to": null, "undo": "000005-20261224T130500Z", "skipped_then": []}""")).Answer;
        check(res?.Undo == "000005-20261224T130500Z" && res.Written!.SequenceEqual(new[] { "tree/CLAUDE.md" }), "outcome: restore answer");
        check(DnaRules.Outcome(Res(0, "{\"taken\": true, \"x\": \"\\ud800\"}")).Answer?.Taken == true, "outcome: a lone UTF-16 half does not lose the answer");

        // ---- what to show
        check(DnaRules.SentenceMatches(Sentence, Sentence) && !DnaRules.SentenceMatches(Sentence.ToLowerInvariant(), Sentence)
              && !DnaRules.SentenceMatches(Sentence + " ", Sentence) && !DnaRules.SentenceMatches(Sentence.Replace(" my ", "  my "), Sentence)
              && !DnaRules.SentenceMatches("", "") && !DnaRules.SentenceMatches("x", null), "sentence: matches exactly");
        var now = Presenter.Date("2026-12-24T15:00:00Z")!.Value;
        check(DnaRules.RowDetail(d.Snapshots[0]) == "you took it · 48 files" && DnaRules.RowDetail(d.Snapshots[2]) == "taken automatically · 1 file"
              && DnaRules.RowDetail(d.Snapshots[1]).Contains("damaged")
              && DnaRules.RowDetail(new DnaSnapshot { Id = "000009-20261224T104200Z", Reason = "before restore" }) == "before a restore", "rows: detail words");
        check(DnaRules.RowTitle(d.Snapshots[0], now, Utc) == "24 Dec at 10:42" && DnaRules.RowTitle(d.Snapshots[1], now, Utc) == "24 Dec at 09:00",
              $"rows: title (from the id when there is no date): {DnaRules.RowTitle(d.Snapshots[0], now, Utc)}");
        check(DnaRules.RowTitle(d.Snapshots[0], Presenter.Date("2027-02-01T00:00:00Z")!.Value, Utc) == "24 Dec 2026 at 10:42", "rows: another year");
        check(DnaRules.RowTitle(d.Snapshots[0], now, Utc with { Twelve = true }) == "24 Dec at 10:42 AM", "rows: 12-hour clock as this PC shows times");
        check(DnaRules.RowTitle(new DnaSnapshot { Id = "x" }, now, Utc) == "Snapshot", "rows: no date at all");
        check(DnaRules.RestoreQuestion(d.Snapshots[0], now, Utc) == "Put your turtle back as it was on 24 Dec at 10:42? " + DnaRules.RestoreMessage
              && DnaRules.RestoreMessage.Contains("stay as they are now"), "restore: the question");
        check(DnaRules.Restored("000005-20261224T130500Z", now, Utc) == "Restored. Undo: restore the snapshot from 24 Dec at 13:05"
              && DnaRules.Restored(null, now, Utc) == "Restored.", "restore: the result line");
        check(DnaRules.IdDate("000005-20261224T130500Z") == Presenter.Date("2026-12-24T13:05:00Z") && DnaRules.IdDate("x") == null, "id date");

        // snapshot before an alert
        check(DnaRules.SnapshotBefore("2026-12-24T12:00:00Z", d.Snapshots)?.Id == "000003-20261224T104200Z"
              && DnaRules.SnapshotBefore("2026-12-24T10:00:00Z", d.Snapshots)?.Id == "000001-20261223T080000Z"
              && DnaRules.SnapshotBefore("2026-12-01T00:00:00Z", d.Snapshots) == null && DnaRules.SnapshotBefore(null, d.Snapshots) == null
              && DnaRules.SnapshotBefore("2026-12-24T10:42:00Z", new[] { d.Snapshots[0] }) == null
              && DnaRules.SnapshotBefore("2026-12-25T00:00:00Z", d.Snapshots.AsEnumerable().Reverse())?.Id == "000003-20261224T104200Z",
              "snapshot before an alert (damaged skipped, strictly before, any order)");
        var dnaAlert = new Safety.Alert { Id = "a2", At = "2026-12-24T12:00:00Z", Sensor = "dna", Text = "changed" };
        var other = new Safety.Alert { Id = "a3", At = "2026-12-24T12:00:00Z", Sensor = "browser", Text = "page" };
        check(DnaRules.RestoreOffer(dnaAlert, d)?.Id == "000003-20261224T104200Z" && DnaRules.RestoreOffer(other, d) == null
              && DnaRules.RestoreOffer(dnaAlert, null) == null, "restore offer on a safety alert");

        // auto timing
        var t0 = DateTimeOffset.FromUnixTimeSeconds(2_000_000_000);
        check(DnaRules.AutoDue(null, t0, true, d) && !DnaRules.AutoDue(t0.AddSeconds(-3599), t0, true, d) && DnaRules.AutoDue(t0.AddSeconds(-3600), t0, true, d)
              && !DnaRules.AutoDue(null, t0, false, d) && !DnaRules.AutoDue(null, t0, true, null)
              && !DnaRules.AutoDue(null, t0, true, new Dna()) && !DnaRules.AutoDue(null, t0, true, new Dna { OrgId = "" }), "auto: hourly, set-up turtles only");

        // held
        var hd = Dna.From(JsonNode.Parse("""{"org_id":"o","snapshots":[],"password":false,"held":["tree/.mcp.json","private/turtle/folders.json"],"held_urls":["https://x.example/v1"],"held_notes":["n"]}"""))!;
        check(hd.Held.Count == 2 && DnaRules.HeldWords(hd.Held) == ".mcp.json, shared folders" && hd.HeldUrls.Count == 1 && hd.HeldNotes.Count == 1, "held: decode and words");
        check(Dna.From(JsonNode.Parse("""{"org_id":"o","snapshots":[],"held":5}"""))!.Held.Count == 0, "held: odd = none");

        // the person's words: no internal vocabulary, and Windows words (no Mac, no Keychain)
        var texts = typeof(DnaWords).GetFields().Where(f => f.IsLiteral).Select(f => (string)f.GetRawConstantValue()!)
            .Append(DnaRules.RestoreMessage).Concat(d.Snapshots.Select(DnaRules.RowDetail))
            .Concat(Enum.GetValues<DnaSecretPurpose>().SelectMany(p => new[] { DnaSecret.Title(p), DnaSecret.Action(p) })).ToList();
        foreach (var tx in texts)
            foreach (var w in new[] { "DNA", "dna", "seq", "wrap", "Keychain", "immune", "mesh", "org_id", "box key", "Mac" })
                check(!tx.Contains(w, StringComparison.Ordinal), $"words: \"{w}\" in: {tx}");
        check(texts.Count > 30, $"words: {texts.Count} texts checked");

        // the password form (DNASecretSheet.ready)
        check(!DnaSecret.Ready(DnaSecretPurpose.Set, "", "a", "") && DnaSecret.Ready(DnaSecretPurpose.Set, "", "a", "b")
              && !DnaSecret.Ready(DnaSecretPurpose.Change, "", "a", "a") && DnaSecret.Ready(DnaSecretPurpose.Change, "o", "a", "a")
              && !DnaSecret.Ready(DnaSecretPurpose.Remove, "", "", "") && DnaSecret.Ready(DnaSecretPurpose.Remove, "o", "", "")
              && !DnaSecret.Ready(DnaSecretPurpose.Restore, "", "", "") && DnaSecret.Ready(DnaSecretPurpose.Restore, "", "p", ""),
              "password form: ready");
        check(DnaSecret.Warns(DnaSecretPurpose.Set) && DnaSecret.Warns(DnaSecretPurpose.Change) && !DnaSecret.Warns(DnaSecretPurpose.Remove)
              && !DnaSecret.Warns(DnaSecretPurpose.Restore), "password form: the warning and sentence first for set and change");

        // ---- the model on the UI check's sample (commands recorded; the sample answers like the toolkit)
        var sampleFile = Path.Combine(root, "win", "UiCheck", "sample_state.json");
        var m = AppModel.Sample(sampleFile, null);
        m.LoadSampleSnapshots(sampleFile);
        var sd = m.Dna;
        check(sd != null && sd.OrgId == "sample-turtle" && sd.Snapshots.Count == 4 && sd.Held.Count == 2 && !sd.Password,
              "sample: sample_snapshots loads (4 snapshots, 2 held, no password)");
        var store = (MemoryKeyStore)m.SnapshotKeys;
        void W(Task x) => x.GetAwaiter().GetResult();
        T R<T>(Task<T> x) => x.GetAwaiter().GetResult();
        List<string> Last() => m.Toolkit.Ran.Last().Args.ToList();
        bool NoSecretsInArgs() => m.Toolkit.Ran.All(c => c.Args.All(a => !a.Contains(Box[..8]) && !a.Contains("sample-pw") && !a.Contains("\"box\"") && !a.Contains(Sentence)));

        W(m.DnaTakeSnapshot());
        var first = DnaKeyStore.Get(store, "sample-turtle");
        check(Last().SequenceEqual(DnaRules.SnapshotArgs) && first != null && m.DnaNote == "Snapshot taken: 48 files." && !m.DnaNoteIsError
              && m.Dna!.Snapshots.Count == 5, $"take: runs `turtle dna snapshot --keys-stdin`, keys made and kept, says so ({m.DnaNote})");
        check(first?.Seq == 5, $"take: the answer's seq is kept with the keys ({first?.Seq})");
        W(m.DnaTakeSnapshot());
        var kept = DnaKeyStore.Get(store, "sample-turtle");
        check(kept != null && kept.Box == first!.Box && kept.Sign == first.Sign && kept.Seq == 6, "take again: the same keys (never made anew), seq up");

        // restore: the newest goes back at once; an older one asks first, then with --older-ok
        var newest = m.Dna!.Snapshots[0];
        var olderOne = m.Dna.Snapshots.First(s => s.Id == "000003-20261226T120000Z");
        var o1 = R(m.DnaRestore(olderOne, null, false));
        check(o1.Kind == DnaOutcomeKind.Older && Last().SequenceEqual(DnaRules.RestoreArgs(olderOne.Id)!), $"restore older: asks (Older), {o1.Message}");
        var o2 = R(m.DnaRestore(olderOne, null, true));
        check(o2.Kind == DnaOutcomeKind.Ok && Last().Contains("--older-ok") && m.DnaNote!.StartsWith("Restored. Undo: restore the snapshot from ", StringComparison.Ordinal),
              $"restore older confirmed: --older-ok, says how to undo ({m.DnaNote})");
        newest = m.Dna.Snapshots[0];
        check(R(m.DnaRestore(newest, null, false)).Kind == DnaOutcomeKind.Ok, "restore newest: no older question");

        // the password: wrong sentence refused; set; change with a wrong old password; remove
        var bad1 = R(m.DnaPassword(DnaSecretPurpose.Set, DnaRules.SetSecret("sample-pw", "sample-pw", "I understand")));
        check(bad1.Kind == DnaOutcomeKind.Refused && !m.Dna.Password, "password set: the sentence must match");
        var set = R(m.DnaPassword(DnaSecretPurpose.Set, DnaRules.SetSecret("sample-pw", "sample-pw", Sentence)));
        check(set.Kind == DnaOutcomeKind.Ok && m.Dna.Password && m.DnaNote == "Snapshots are protected with your password now."
              && Last().SequenceEqual(DnaRules.PasswordArgs(DnaSecretPurpose.Set)), "password set: runs `dna password set`, says so");
        var wrong = R(m.DnaPassword(DnaSecretPurpose.Change, DnaRules.ChangeSecret("nope", "b", "b", Sentence)));
        check(wrong.Kind == DnaOutcomeKind.WrongSecret && m.Dna.Password, "password change: a wrong current password is WrongSecret");
        W(m.DnaTakeSnapshot());
        var locked = m.Dna.Snapshots[0];
        check(locked.NeedsPassword, "a snapshot taken with a password set is locked with it");
        check(R(m.DnaRestore(locked, "nope", false)).Kind == DnaOutcomeKind.WrongSecret, "restore protected: a wrong password is WrongSecret");
        check(R(m.DnaRestore(locked, "sample-pw", false)).Kind == DnaOutcomeKind.Ok, "restore protected: the password opens it");
        var rm = R(m.DnaPassword(DnaSecretPurpose.Remove, DnaRules.RemoveSecret("sample-pw")));
        check(rm.Kind == DnaOutcomeKind.Ok && !m.Dna.Password && m.DnaNote == "The password is removed. Snapshots on this PC open without it.", "password remove");

        int before = m.Toolkit.Ran.Count;
        var half = R(m.DnaPassword(DnaSecretPurpose.Remove, DnaRules.RemoveSecret("x\ud800")));
        check(half.Kind == DnaOutcomeKind.WrongSecret && m.Toolkit.Ran.Count == before, "password: an unwritable password never runs a command");

        // put back what was held (no keys needed)
        W(m.DnaPutBackHeld());
        check(Last().SequenceEqual(DnaRules.PutBackHeldArgs) && m.Dna.Held.Count == 0 && m.DnaNote!.StartsWith("Put back."), "held: put back");
        check(NoSecretsInArgs(), "no key, password or sentence ever in a command's arguments");
        check(m.Toolkit.Ran.Where(c => c.Args.Count > 1 && c.Args[1] == "dna").All(c => c.Args.Contains("--keys-stdin") || c.Args.SequenceEqual(DnaRules.PutBackHeldArgs)),
              "every keyed command says --keys-stdin");

        // keys unreachable: said in the window's words, and nothing runs
        int ran = m.Toolkit.Ran.Count;
        store.Unreachable = true;
        W(m.DnaTakeSnapshot());
        check(m.Toolkit.Ran.Count == ran && m.DnaNoteIsError && m.DnaNote == DnaWords.KeysUnreachable + ". " + DnaWords.KeysHelp,
              $"keys unreachable: nothing runs, the window says so ({m.DnaNote})");
        var ro = R(m.DnaRestore(m.Dna.Snapshots[0], null, false));
        check(ro.Kind == DnaOutcomeKind.Refused && m.Toolkit.Ran.Count == ran, "keys unreachable: restore refused before anything runs");
        store.Unreachable = false;

        // no store at all (a model the app has not given one): unreachable, never made
        var m2 = AppModel.Sample(sampleFile, null);
        m2.LoadSampleSnapshots(sampleFile);
        m2.SnapshotKeys = NoKeyStore.Instance;
        W(m2.DnaTakeSnapshot());
        check(m2.Toolkit.Ran.Count == 0 && m2.DnaNoteIsError, "no store: nothing runs");

        // ---- review m1: one snapshot action at a time; keys made once; the stored seq never goes down
        var m3 = AppModel.Sample(sampleFile, null);
        m3.LoadSampleSnapshots(sampleFile);
        var slow = new SlowStore();
        m3.SnapshotKeys = slow;
        var auto = m3.DnaAuto();                   // the hourly one starts first (its store reads are slow)
        var take = m3.DnaTakeSnapshot();           // the button meanwhile
        var pw = m3.DnaPassword(DnaSecretPurpose.Set, DnaRules.SetSecret("sample-pw", "sample-pw", Sentence));
        Task.WhenAll(auto, take, pw).GetAwaiter().GetResult();
        check(slow.Boxes.Count == 1, $"m1: concurrent snapshot actions make the keys once ({slow.Boxes.Count} sets made)");
        check(slow.MaxConcurrent == 1, $"m1: the key store is used by one action at a time ({slow.MaxConcurrent} at once)");
        check(slow.Seqs.Zip(slow.Seqs.Skip(1)).All(x => x.Second >= x.First), $"m1: seq kept never goes down ({string.Join(",", slow.Seqs)})");
        // an action that started with an older copy of the keys never lowers what is stored
        var cur3 = DnaKeyStore.Get(slow, "sample-turtle")!;
        DnaKeyStore.Put(slow, "sample-turtle", cur3 with { Seq = 100 });
        _ = R(m3.DnaRun(DnaRules.SnapshotArgs, ("sample-turtle", cur3 with { Seq = 1 }), null));
        check(DnaKeyStore.Get(slow, "sample-turtle")?.Seq == 100, $"m1: a stale copy (seq 1) never lowers the stored seq 100 ({DnaKeyStore.Get(slow, "sample-turtle")?.Seq})");
        // the hourly one skips while a button's action runs (it does not wait or make keys)
        slow.Hold = true;
        var t2 = m3.DnaTakeSnapshot();
        int before3 = m3.Toolkit.Ran.Count;
        W(m3.DnaAuto());
        check(m3.Toolkit.Ran.Count == before3, "m1: the hourly snapshot is skipped while another snapshot action runs");
        slow.Hold = false;
        W(t2);

        // Snapshots live in Settings (owner 2026-12-27): Show asks for Settings at Snapshots, with the highlight
        var asked = new List<SettingsPlace>();
        m.SettingsRequested += asked.Add;
        m.ShowSnapshots("000003-20261226T120000Z");
        check(asked.SequenceEqual(new[] { SettingsPlace.Snapshots }) && m.DnaHighlight == "000003-20261226T120000Z", "show snapshots: Settings at Snapshots, with a highlight");
        m.ShowSafety();
        check(asked.SequenceEqual(new[] { SettingsPlace.Snapshots, SettingsPlace.Safety }), "show safety: Settings at Safety");
        m.CloseSnapshots();
        check(m.DnaHighlight == null, "Settings closed clears the highlight");

        // the toolkit's sentence in the sample is the toolkit's own (core/turtle/dna.py SENTENCE)
        var dnaPy = Path.Combine(root, "core", "turtle", "dna.py");
        if (File.Exists(dnaPy))
            check(File.ReadAllText(dnaPy).Contains($"SENTENCE = \"{Sentence}\""), "the sample's sentence is the toolkit's");
        _ = JsonSerializer.Serialize(m.Dna);          // the window serialises it for its redraw key: must not throw
    }
}

/// A key store whose reads take time (so two actions would overlap) and that records what was kept.
sealed class SlowStore : IKeyStore
{
    readonly MemoryKeyStore inner = new();
    int inside;
    public int MaxConcurrent;
    public volatile bool Hold;
    public readonly HashSet<string> Boxes = new();
    public readonly List<int> Seqs = new();

    T In<T>(Func<T> f)
    {
        var n = Interlocked.Increment(ref inside);
        lock (Seqs) MaxConcurrent = Math.Max(MaxConcurrent, n);
        try
        {
            Thread.Sleep(40);
            while (Hold) Thread.Sleep(10);
            return f();
        }
        finally { Interlocked.Decrement(ref inside); }
    }

    public bool? Has(string service, string account) => In(() => inner.Has(service, account));
    public byte[]? Get(string service, string account) => In(() => inner.Get(service, account));
    public bool Put(string service, string account, byte[] value) => In(() =>
    {
        if (DnaKeys.Decode(value) is DnaKeys k) lock (Seqs) { Boxes.Add(k.Box); Seqs.Add(k.Seq); }
        return inner.Put(service, account, value);
    });
}
