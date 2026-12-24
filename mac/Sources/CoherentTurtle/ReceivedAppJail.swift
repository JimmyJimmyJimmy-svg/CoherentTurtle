import AppKit
import SwiftUI
import TurtleCore
import WebKit

// 0.2 M2: a single-file app (html or svg) another turtle shared opens ONLY here: never in Quick Look, a browser or the
// app runtime. Its own window with a WKWebView that has fresh non-persistent storage, no message handlers (no bridge
// to the app), no popups, no downloads; the bytes are served through a custom scheme with a content policy that
// allows no network; a content rule list blocks every load but that scheme; only the first load may navigate. If the
// rule list cannot be compiled the app is not opened (never an unprotected view). The rules themselves are in
// TurtleCore (ReceivedJail) and tested on Linux.

/// The rule list, compiled when an app is opened.
@MainActor
enum JailRules {
    static func compile() async -> WKContentRuleList? {
        guard let store = WKContentRuleListStore.default() else { return nil }
        return await withCheckedContinuation { (c: CheckedContinuation<WKContentRuleList?, Never>) in
            store.compileContentRuleList(forIdentifier: ReceivedJail.ruleListId,
                                         encodedContentRuleList: ReceivedJail.ruleListJSON) { list, error in
                c.resume(returning: error == nil ? list : nil)
            }
        }
    }
}

/// WebKit's private switches for WebRTC and media capture (WKPreferences `_setPeerConnectionEnabled:` etc.), called
/// only after responds(to:), through the method's own C entry point (never perform(_:with:) with a Bool).
@MainActor
enum JailPrefs {
    /// The setter names this WebKit answers to (on a throwaway WKPreferences).
    static func available() -> Set<String> {
        let p = WKPreferences()
        let all = [ReceivedJail.peerConnectionSetter] + ReceivedJail.optionalMediaSetters
        return Set(all.filter { p.responds(to: NSSelectorFromString($0)) })
    }

    /// May a received app open here at all (WebRTC can be switched off)?
    static var mayOpen: Bool { ReceivedJail.mayOpen(availableSetters: available()) }

    /// Turns WebRTC (required) and media capture (when present) off. False = WebRTC could not be switched off: the
    /// jail must not load anything.
    static func lockDown(_ p: WKPreferences) -> Bool {
        let ok = set(p, ReceivedJail.peerConnectionSetter, false)
        for n in ReceivedJail.optionalMediaSetters { _ = set(p, n, false) }
        return ok
    }

    private static func set(_ p: WKPreferences, _ name: String, _ value: Bool) -> Bool {
        let sel = NSSelectorFromString(name)
        guard p.responds(to: sel) else { return false }
        typealias Setter = @convention(c) (AnyObject, Selector, Bool) -> Void
        let f = unsafeBitCast(p.method(for: sel), to: Setter.self)
        f(p, sel, value)
        return true
    }
}

/// The window's content: a banner saying where the app came from and that it is cut off, then the app.
struct ReceivedAppJail: View {
    @EnvironmentObject var m: AppModel
    let title: String
    let sender: String
    let data: Data?
    let mime: String?
    let rules: WKContentRuleList?
    var host: String = ReceivedJail.newHost()

    var body: some View {
        VStack(spacing: 0) {
            banner
            Divider()
            if let d = data, let mt = mime, let r = rules, JailPrefs.mayOpen {
                JailWebView(data: d, mime: mt, host: host, rules: r)
            } else {
                refused
            }
        }
        .frame(minWidth: 640, idealWidth: 900, maxWidth: .infinity, minHeight: 480, idealHeight: 680,
               maxHeight: .infinity)
    }

    var banner: some View {
        HStack(spacing: 8) {
            Image(systemName: "lock.shield").foregroundColor(Brand.teal).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 1) {
                Text(verbatim: title).font(.callout.weight(.medium)).lineLimit(1).truncationMode(.tail)
                Text(verbatim: "Shared app from \(sender), running cut off from the internet and your files.")
                    .font(.caption).foregroundColor(.secondary).lineLimit(2)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer()
            Button("Close") { m.windows.closeJail() }.keyboardShortcut(.cancelAction)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(Color.secondary.opacity(0.08))
    }

    var refused: some View {
        VStack(spacing: 8) {
            Image(systemName: "exclamationmark.shield").font(.system(size: 30)).foregroundColor(.secondary)
            Text("This app can't be opened safely on this Mac.").font(.callout)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

/// The WKWebView itself. Made once per window; nothing is passed in after it is made.
struct JailWebView: NSViewRepresentable {
    let data: Data
    let mime: String
    let host: String
    let rules: WKContentRuleList

    func makeCoordinator() -> JailGuard { JailGuard(host: host) }

    func makeNSView(context: Context) -> WKWebView {
        JailWebView.make(data: data, mime: mime, host: host, rules: rules, delegate: context.coordinator)
            ?? WKWebView(frame: .zero)          // WebRTC could not be switched off: an empty view, nothing loaded
    }

    /// The jail's web view, loading the app; nil when WebRTC cannot be switched off (never opened with it on).
    /// Also used by the CI check (Checks.jailCheck), so what is checked is what the person gets.
    static func make(data: Data, mime: String, host: String, rules: WKContentRuleList, delegate g: JailGuard) -> WKWebView? {
        let cfg = WKWebViewConfiguration()
        guard JailPrefs.lockDown(cfg.preferences) else { return nil }
        cfg.websiteDataStore = WKWebsiteDataStore.nonPersistent()      // fresh storage for every open
        cfg.preferences.javaScriptCanOpenWindowsAutomatically = false
        cfg.preferences.isFraudulentWebsiteWarningEnabled = false     // no lookups leave the Mac either
        cfg.setURLSchemeHandler(JailScheme(data: data, mime: mime, host: host), forURLScheme: ReceivedJail.scheme)
        cfg.userContentController.add(rules)
        cfg.userContentController.addUserScript(WKUserScript(source: ReceivedJail.noPeerConnections,
                                                             injectionTime: .atDocumentStart, forMainFrameOnly: false))
        // no script message handlers: nothing in the page can call the app
        let wv = WKWebView(frame: .zero, configuration: cfg)
        wv.navigationDelegate = g
        wv.uiDelegate = g
        wv.allowsLinkPreview = false
        wv.allowsBackForwardNavigationGestures = false
        if let u = ReceivedJail.url(host: host) { wv.load(URLRequest(url: u)) }
        return wv
    }

    func updateNSView(_ v: WKWebView, context: Context) {}

    static func dismantleNSView(_ v: WKWebView, coordinator: JailGuard) {
        v.stopLoading()
        v.navigationDelegate = nil
        v.uiDelegate = nil
    }
}

/// Serves the one file at turtle-received://<host>/ with its content policy; anything else fails.
final class JailScheme: NSObject, WKURLSchemeHandler {
    let data: Data
    let mime: String
    let host: String

    init(data: Data, mime: String, host: String) {
        self.data = data; self.mime = mime; self.host = host
    }

    func webView(_ webView: WKWebView, start urlSchemeTask: WKURLSchemeTask) {
        guard let u = urlSchemeTask.request.url, ReceivedJail.serves(u, host: host),
              let r = HTTPURLResponse(url: u, statusCode: 200, httpVersion: "HTTP/1.1",
                                      headerFields: ReceivedJail.headers(mime: mime, length: data.count))
        else {
            urlSchemeTask.didFailWithError(URLError(.resourceUnavailable))
            return
        }
        urlSchemeTask.didReceive(r)
        urlSchemeTask.didReceive(data)
        urlSchemeTask.didFinish()
    }

    func webView(_ webView: WKWebView, stop urlSchemeTask: WKURLSchemeTask) {}
}

/// Allows the first load of our address (then only jumps inside the page); cancels every other navigation, every
/// response the view cannot show (no downloads) and every new window.
@MainActor
final class JailGuard: NSObject, WKNavigationDelegate, WKUIDelegate {
    let host: String
    var firstLoadDone = false

    init(host: String) { self.host = host }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction) async
        -> WKNavigationActionPolicy {
        if navigationAction.shouldPerformDownload { return .cancel }          // no downloads, ever
        let get = (navigationAction.request.httpMethod ?? "GET").uppercased() == "GET"
        let main = navigationAction.targetFrame?.isMainFrame == true
        guard get, main, ReceivedJail.navigationAllowed(navigationAction.request.url, host: host,
                                                        firstLoadDone: firstLoadDone) else { return .cancel }
        firstLoadDone = true
        return .allow
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse) async
        -> WKNavigationResponsePolicy {
        guard navigationResponse.canShowMIMEType, ReceivedJail.serves(navigationResponse.response.url, host: host)
        else { return .cancel }
        return .allow
    }

    /// No camera or microphone for a shared app.
    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
                 initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType) async -> WKPermissionDecision {
        .deny
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        nil
    }
}

/// Drops the jail's content when its window closes (the page stops running; nothing is kept for the next open).
@MainActor
final class JailWindowCloser: NSObject, NSWindowDelegate {
    func windowWillClose(_ notification: Notification) {
        guard let w = notification.object as? NSWindow else { return }
        // after the close (its own Close button may be what is running now)
        DispatchQueue.main.async { w.contentViewController = nil }
    }
}
