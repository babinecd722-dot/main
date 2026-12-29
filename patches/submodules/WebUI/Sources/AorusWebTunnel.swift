import AorusFeatureAccess
import Foundation
import Network
import WebKit

// AorusGram: bot mini apps and the in-process VLESS tunnel.
//
// A WKWebView carries its own network stack in a separate process. It never sees the
// loopback SOCKS endpoint TelegramCore is pointed at, so a mini app opened while the
// tunnel is up would otherwise reach the bot's host on a direct route — the one hole
// left in an otherwise fully tunnelled client, and the one that exposes the real IP
// to a third-party web host.
//
// Read the endpoint from the same in-process bridge as the network and call layers.

private let aorusTunnelSuiteName = "ng.session.store"
private let aorusTunnelRequirementKey = "b4f013e2-54e9-4e4d-b2e1-30edc1e5b7ca"

/// Deliberately closed — nothing ever listens here. Pointing a web view at it fails the
/// load instead of letting it out directly while the core is still starting.
private let aorusTunnelClosedPort: UInt16 = 38_190

/// Whether an active subscription requires everything to go through the tunnel.
/// Defaults to `true`: a verdict that cannot be read must never open a direct route.
func aorusWebTunnelIsRequired() -> Bool {
    guard let store = UserDefaults(suiteName: aorusTunnelSuiteName),
          let requirement = store.dictionary(forKey: aorusTunnelRequirementKey),
          (requirement["launch"] as? String) == AorusLocalSOCKS.launchID,
          let pid = requirement["pid"] as? NSNumber,
          pid.int32Value == ProcessInfo.processInfo.processIdentifier,
          let required = requirement["required"] as? NSNumber else {
        return true
    }
    return required.boolValue || AorusLocalSOCKS.selectionRequiresTunnel(in: store)
}

/// Whether a mini app may be opened at all right now.
///
/// iOS 17 is the first release that can route a WKWebView through a SOCKS5 proxy, via
/// `WKWebsiteDataStore.proxyConfigurations`. Below it there is no supported mechanism —
/// WKWebView ignores URLProtocol and the app's proxy settings alike — so a mini app is
/// refused rather than loaded outside the tunnel.
func aorusWebTunnelAllowsMiniApps() -> Bool {
    guard aorusWebTunnelIsRequired() else {
        return true
    }
    if #available(iOS 17.0, *) {
        return AorusLocalSOCKS.port != nil
    }
    return false
}

func aorusWebTunnelUnavailableText() -> String {
    return AorusWebTunnelStrings.localized("unavailable")
}

/// Points a web view's data store at the tunnel, or clears it when no subscription
/// requires one. Applied on every mini app launch so a core that restarted — and so
/// landed on a different local port — is picked up without relaunching the app.
@available(iOS 17.0, *)
func aorusWebTunnelApply(to configuration: WKWebViewConfiguration) {
    guard aorusWebTunnelIsRequired() else {
        configuration.websiteDataStore.proxyConfigurations = []
        return
    }
    let livePort = AorusLocalSOCKS.port
    guard let endpointPort = NWEndpoint.Port(rawValue: livePort ?? aorusTunnelClosedPort) else {
        return
    }
    var proxy = ProxyConfiguration(socksv5Proxy: .hostPort(host: "127.0.0.1", port: endpointPort))
    if livePort != nil {
        let credentials = AorusLocalSOCKS.credentials
        proxy.applyCredential(username: credentials.username, password: credentials.password)
    }
    proxy.allowFailover = false
    configuration.websiteDataStore.proxyConfigurations = [proxy]
}
