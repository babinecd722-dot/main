import Foundation
import Network

enum AorusRealityManager {
    static func pluginWebProxyRoute() -> (required: Bool, port: UInt16?) { (false, nil) }
}

enum AorusPluginSandbox {
    // This stand-in makes the approved numeric endpoint an isolated fixture and ensures
    // the URL host cannot accidentally resolve through the machine's network.
    static func publicAddresses(for host: String) -> [String]? {
        host == "aorus-proxy-fixture.invalid" ? ["127.0.0.1"] : nil
    }
}

extension Notification.Name {
    static let aorusProxyConfigUpdated = Notification.Name("aorus-proxy-fixture-route")
}

@main
enum AorusPluginRelayTests {
    static func main() throws {
        guard #available(macOS 14.0, *) else { return }
        let parameters = NWParameters.tcp
        parameters.requiredLocalEndpoint = .hostPort(host: "127.0.0.1", port: .any)
        let listener = try NWListener(using: parameters)
        defer { listener.cancel() }
        let queue = DispatchQueue(label: "aorus-proxy-fixture")
        let ready = DispatchSemaphore(value: 0)
        listener.stateUpdateHandler = { state in if case .ready = state { ready.signal() } }
        listener.newConnectionHandler = { connection in
            connection.start(queue: queue)
            respond(connection, received: Data())
        }
        listener.start(queue: queue)
        precondition(ready.wait(timeout: .now() + 3) == .success)
        let port = listener.port!.rawValue

        let proxyReady = DispatchSemaphore(value: 0)
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 4
        AorusPluginPublicRelay.shared.configuration { route in
            precondition(route != nil)
            configuration.proxyConfigurations = [route!.proxy]
            proxyReady.signal()
        }
        precondition(proxyReady.wait(timeout: .now() + 4) == .success)
        let session = URLSession(configuration: configuration)
        defer { session.invalidateAndCancel() }
        for (host, expected) in [("aorus-proxy-fixture.invalid", true), ("aorus-denied-fixture.invalid", false)] {
            let done = DispatchSemaphore(value: 0)
            let url = URL(string: "http://\(host):\(port)/fixture")!
            session.dataTask(with: url) { data, _, error in
                if expected {
                    precondition(error == nil && data == Data("approved".utf8))
                } else {
                    precondition(error != nil && data == nil)
                }
                done.signal()
            }.resume()
            precondition(done.wait(timeout: .now() + 6) == .success)
        }
        print("Native URLSession used the approved numeric address and rejected the unapproved destination")
    }

    private static func respond(_ connection: NWConnection, received: Data) {
        connection.receive(minimumIncompleteLength: 1, maximumLength: 4096) { data, _, eof, error in
            guard error == nil, !eof, let data, received.count + data.count <= 8192 else { connection.cancel(); return }
            let bytes = received + data
            guard bytes.range(of: Data("\r\n\r\n".utf8)) != nil else { respond(connection, received: bytes); return }
            let request = String(decoding: bytes, as: UTF8.self)
            let body = request.lowercased().contains("host: aorus-proxy-fixture.invalid:") ? "approved" : "wrong host"
            let response = "HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: \(body.utf8.count)\r\n\r\n\(body)"
            connection.send(content: Data(response.utf8), contentContext: .finalMessage, isComplete: true, completion: .contentProcessed { _ in connection.cancel() })
        }
    }
}
