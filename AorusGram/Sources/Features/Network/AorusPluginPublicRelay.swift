import AorusFeatureAccess
import Foundation
import Network

/// Keeps the hostname in the HTTP/WebKit stack for TLS and cookies, but opens only the
/// numeric socket address checked by the resolver. The HTTP client never has to resolve
/// the host again between validation and connection.
@available(iOS 17.0, macOS 14.0, *)
public final class AorusPluginPublicRelay: @unchecked Sendable {
    public static let shared = AorusPluginPublicRelay()

    private let queue = DispatchQueue(label: "com.aorusgram.plugin-public-proxy")
    private let resolver = OperationQueue()
    private let credential = UUID().uuidString + UUID().uuidString
    private let username = "public"
    private var listener: NWListener?
    private var port: NWEndpoint.Port?
    private var clients: [UUID: Client] = [:]
    private var waiting: [((port: UInt16, proxy: ProxyConfiguration)?) -> Void] = []
    private var route = AorusRealityManager.pluginWebProxyRoute()

    private init() {
        resolver.qualityOfService = .utility
        resolver.maxConcurrentOperationCount = 4
        NotificationCenter.default.addObserver(forName: .aorusProxyConfigUpdated, object: nil, queue: nil) { [weak self] _ in
            guard let self else { return }
            self.queue.async {
                let updated = AorusRealityManager.pluginWebProxyRoute()
                guard updated.required != self.route.required || updated.port != self.route.port else { return }
                self.route = updated
                for client in Array(self.clients.values) { client.close() }
            }
        }
    }

    public func configuration(_ completion: @escaping ((port: UInt16, proxy: ProxyConfiguration)?) -> Void) {
        queue.async {
            if let port = self.port {
                completion((port.rawValue, self.configuration(port: port)))
                return
            }
            guard self.waiting.count < 64 else {
                completion(nil)
                return
            }
            self.waiting.append(completion)
            if self.listener == nil { self.startListener() }
        }
    }

    private func startListener() {
        let parameters = NWParameters.tcp
        parameters.requiredLocalEndpoint = .hostPort(host: "127.0.0.1", port: .any)
        guard let listener = try? NWListener(using: parameters) else {
            deliverConfiguration(nil)
            return
        }
        self.listener = listener
        listener.newConnectionHandler = { [weak self] connection in
            guard let self, self.clients.count < 96,
                  case let .hostPort(host, _) = connection.endpoint,
                  host == NWEndpoint.Host("127.0.0.1") else { connection.cancel(); return }
            let id = UUID()
            let client = Client(
                incoming: connection, queue: self.queue, resolver: self.resolver,
                username: self.username, password: self.credential
            ) { [weak self] in self?.clients.removeValue(forKey: id) }
            self.clients[id] = client
            client.start()
        }
        listener.stateUpdateHandler = { [weak self, weak listener] state in
            guard let self, let listener, self.listener === listener else { return }
            switch state {
            case .ready:
                self.port = listener.port
                self.deliverConfiguration(self.port.map { ($0.rawValue, self.configuration(port: $0)) })
            case .failed, .cancelled:
                self.listener = nil
                self.port = nil
                listener.cancel()
                self.deliverConfiguration(nil)
            default:
                break
            }
        }
        listener.start(queue: queue)
        queue.asyncAfter(deadline: .now() + 2.0) { [weak self, weak listener] in
            guard let self, let listener, self.listener === listener, self.port == nil else { return }
            self.listener = nil
            listener.cancel()
            self.deliverConfiguration(nil)
        }
    }

    private func deliverConfiguration(_ proxy: (port: UInt16, proxy: ProxyConfiguration)?) {
        let callbacks = waiting
        waiting.removeAll()
        for callback in callbacks { callback(proxy) }
    }

    private func configuration(port: NWEndpoint.Port) -> ProxyConfiguration {
        var proxy = ProxyConfiguration(socksv5Proxy: .hostPort(host: "127.0.0.1", port: port))
        proxy.applyCredential(username: username, password: credential)
        proxy.allowFailover = false
        return proxy
    }

    /// All state and socket callbacks are serialized on the listener's queue. The DNS
    /// lookup and nothing else runs separately, so a slow resolver cannot block a relay.
    private final class Client: @unchecked Sendable {
        private let incoming: NWConnection
        private let queue: DispatchQueue
        private let resolver: OperationQueue
        private let username: Data
        private let password: Data
        private let didClose: () -> Void
        private var outgoing: NWConnection?
        private var connected = false
        private var closed = false
        private var readSides = 2

        init(incoming: NWConnection, queue: DispatchQueue, resolver: OperationQueue, username: String, password: String, didClose: @escaping () -> Void) {
            self.incoming = incoming
            self.queue = queue
            self.resolver = resolver
            self.username = Data(username.utf8)
            self.password = Data(password.utf8)
            self.didClose = didClose
        }

        func start() {
            incoming.stateUpdateHandler = { [weak self] state in
                guard let self else { return }
                switch state {
                case .ready: self.negotiate()
                case .failed, .cancelled: self.close()
                default: break
                }
            }
            incoming.start(queue: queue)
            queue.asyncAfter(deadline: .now() + 15.0) { [weak self] in
                if let self, !self.connected { self.close() }
            }
        }

        private func negotiate() {
            receive(incoming, count: 2) { client, header in
                guard header.first == 5, let length = header.last, length > 0 else { client.close(); return }
                client.receive(client.incoming, count: Int(length)) { client, methods in
                    guard methods.contains(2) else { client.reject(Data([5, 255])); return }
                    client.send(client.incoming, data: Data([5, 2])) { $0.authenticate() }
                }
            }
        }

        private func authenticate() {
            receive(incoming, count: 2) { client, header in
                guard header.first == 1, let length = header.last, length > 0 else { client.close(); return }
                client.receive(client.incoming, count: Int(length)) { client, user in
                    client.receive(client.incoming, count: 1) { client, size in
                        guard let length = size.first, length > 0 else { client.close(); return }
                        client.receive(client.incoming, count: Int(length)) { client, pass in
                            guard user == client.username, pass == client.password else { client.reject(Data([1, 1])); return }
                            client.send(client.incoming, data: Data([1, 0])) { $0.readDestination() }
                        }
                    }
                }
            }
        }

        private func readDestination() {
            receive(incoming, count: 4) { client, header in
                guard header.prefix(3) == Data([5, 1, 0]), let addressType = header.last else {
                    client.replyFailure(code: 7)
                    return
                }
                if addressType == 3 {
                    client.receive(client.incoming, count: 1) { client, size in
                        guard let count = size.first, count > 0 else { client.replyFailure(code: 8); return }
                        client.readDestination(type: addressType, length: Int(count))
                    }
                } else if addressType == 1 || addressType == 4 {
                    client.readDestination(type: addressType, length: addressType == 1 ? 4 : 16)
                } else {
                    client.replyFailure(code: 8)
                }
            }
        }

        private func readDestination(type: UInt8, length: Int) {
            receive(incoming, count: length + 2) { client, payload in
                let rawHost = payload.prefix(length)
                let portValue = payload.suffix(2).reduce(UInt16(0)) { ($0 << 8) | UInt16($1) }
                let host: String?
                switch type {
                case 1: host = IPv4Address(Data(rawHost))?.debugDescription
                case 4: host = IPv6Address(Data(rawHost))?.debugDescription
                default: host = String(data: Data(rawHost), encoding: .utf8)
                }
                guard let host, portValue > 0, let port = NWEndpoint.Port(rawValue: portValue) else {
                    client.replyFailure(code: 8)
                    return
                }
                client.resolver.addOperation { [weak client] in
                    let addresses = AorusPluginSandbox.publicAddresses(for: host)
                    client?.queue.async { [weak client] in
                        guard let client, !client.closed else { return }
                        guard let addresses else { client.replyFailure(code: 2); return }
                        client.openApprovedEndpoint(addresses: addresses[...], port: port)
                    }
                }
            }
        }

        private func openApprovedEndpoint(addresses: ArraySlice<String>, port: NWEndpoint.Port) {
            guard let address = addresses.first else { replyFailure(code: 4); return }
            let endpoint: NWEndpoint.Host
            if let ipv4 = IPv4Address(address) { endpoint = .ipv4(ipv4) }
            else if let ipv6 = IPv6Address(address) { endpoint = .ipv6(ipv6) }
            else { replyFailure(code: 8); return }
            let route = AorusRealityManager.pluginWebProxyRoute()
            let connection: NWConnection
            if route.required {
                guard let value = route.port, let loopback = NWEndpoint.Port(rawValue: value) else {
                    replyFailure(code: 2)
                    return
                }
                connection = NWConnection(host: "127.0.0.1", port: loopback, using: .tcp)
            } else {
                connection = NWConnection(host: endpoint, port: port, using: .tcp)
            }
            outgoing = connection
            let tryNext: (Client) -> Void = { [weak connection] client in
                client.outgoing = nil
                connection?.stateUpdateHandler = nil
                connection?.cancel()
                client.openApprovedEndpoint(addresses: addresses.dropFirst(), port: port)
            }
            connection.stateUpdateHandler = { [weak self, weak connection] state in
                guard let self, let connection, self.outgoing === connection, !self.closed else { return }
                switch state {
                case .ready:
                    if route.required { self.connectThroughTunnel(connection, endpoint: endpoint, port: port, tryNext: tryNext) }
                    else { self.runRelay(connection) }
                case .failed:
                    if self.connected { self.close(); return }
                    tryNext(self)
                case .cancelled:
                    self.close()
                default:
                    break
                }
            }
            connection.start(queue: queue)
        }

        private func connectThroughTunnel(_ connection: NWConnection, endpoint: NWEndpoint.Host, port: NWEndpoint.Port, tryNext: @escaping (Client) -> Void) {
            send(connection, data: Data([5, 1, 2])) { client in
                client.receive(connection, count: 2) { client, reply in
                    guard reply == Data([5, 2]) else { client.replyFailure(code: 2); return }
                    client.send(connection, data: AorusLocalSOCKS.authenticationRequest) { client in
                        client.receive(connection, count: 2) { client, reply in
                            guard reply == Data([1, 0]) else { client.replyFailure(code: 2); return }
                            var request = Data([5, 1, 0])
                            switch endpoint {
                            case .ipv4(let value): request.append(1); request.append(value.rawValue)
                            case .ipv6(let value): request.append(4); request.append(value.rawValue)
                            case .name: client.replyFailure(code: 8); return
                            @unknown default: client.replyFailure(code: 8); return
                            }
                            request.append(UInt8(port.rawValue >> 8))
                            request.append(UInt8(truncatingIfNeeded: port.rawValue))
                            client.send(connection, data: request) { $0.readTunnelReply(connection, tryNext: tryNext) }
                        }
                    }
                }
            }
        }

        private func readTunnelReply(_ connection: NWConnection, tryNext: @escaping (Client) -> Void) {
            receive(connection, count: 4) { client, reply in
                guard reply.prefix(3) == Data([5, 0, 0]), let type = reply.last else { tryNext(client); return }
                switch type {
                case 1: client.receive(connection, count: 6) { client, _ in client.runRelay(connection) }
                case 4: client.receive(connection, count: 18) { client, _ in client.runRelay(connection) }
                case 3:
                    client.receive(connection, count: 1) { client, length in
                        guard let count = length.first else { client.close(); return }
                        client.receive(connection, count: Int(count) + 2) { client, _ in client.runRelay(connection) }
                    }
                default: client.replyFailure(code: 8)
                }
            }
        }

        private func runRelay(_ connection: NWConnection) {
            connected = true
            send(incoming, data: Data([5, 0, 0, 1, 0, 0, 0, 0, 0, 0])) { client in
                client.relay(from: client.incoming, to: connection)
                client.relay(from: connection, to: client.incoming)
            }
        }

        private func relay(from source: NWConnection, to destination: NWConnection) {
            source.receive(minimumIncompleteLength: 1, maximumLength: 64 * 1024) { [weak self] data, _, eof, error in
                guard let self, !self.closed else { return }
                guard error == nil else { self.close(); return }
                destination.send(content: data, contentContext: eof ? .finalMessage : .defaultMessage, isComplete: eof,
                    completion: .contentProcessed { [weak self] error in
                        guard let self, !self.closed else { return }
                        guard error == nil else { self.close(); return }
                        if eof {
                            self.readSides -= 1
                            if self.readSides == 0 { self.close() }
                        } else {
                            self.relay(from: source, to: destination)
                        }
                    })
            }
        }

        private func receive(_ connection: NWConnection, count: Int, then: @escaping (Client, Data) -> Void) {
            connection.receive(minimumIncompleteLength: count, maximumLength: count) { [weak self] bytes, _, _, error in
                guard let self, !self.closed else { return }
                guard let bytes, bytes.count == count, error == nil else { self.close(); return }
                then(self, bytes)
            }
        }

        private func send(_ connection: NWConnection, data: Data, then: @escaping (Client) -> Void) {
            connection.send(content: data, completion: .contentProcessed { [weak self] error in
                guard let self, !self.closed else { return }
                guard error == nil else { self.close(); return }
                then(self)
            })
        }

        private func replyFailure(code: UInt8) { reject(Data([5, code, 0, 1, 0, 0, 0, 0, 0, 0])) }
        private func reject(_ message: Data) { send(incoming, data: message) { $0.close() } }

        func close() {
            guard !closed else { return }
            closed = true
            incoming.stateUpdateHandler = nil
            incoming.cancel()
            outgoing?.stateUpdateHandler = nil
            outgoing?.cancel()
            outgoing = nil
            didClose()
        }
    }
}

/// Reuses a native session for each consumer while discarding it if the local relay restarts.
public final class AorusPluginHTTPSession {
    private let configuration: URLSessionConfiguration
    private weak var delegate: URLSessionDelegate?
    private let lock = NSLock()
    private var active: (port: UInt16?, session: URLSession)?

    public init(configuration: URLSessionConfiguration, delegate: URLSessionDelegate) {
        self.configuration = configuration
        self.delegate = delegate
    }

    public func get(_ completion: @escaping (URLSession?) -> Void) {
        if #available(iOS 17.0, macOS 14.0, *) {
            AorusPluginPublicRelay.shared.configuration { [self] route in
                guard let route else { completion(nil); return }
                completion(session(port: route.port) {
                    $0.proxyConfigurations = [route.proxy]
                })
            }
        } else {
            completion(session(port: nil) { _ in })
        }
    }

    private func session(port: UInt16?, configure: (URLSessionConfiguration) -> Void) -> URLSession? {
        lock.lock()
        defer { lock.unlock() }
        if let active, active.port == port { return active.session }
        guard let delegate else { return nil }
        configure(configuration)
        let session = URLSession(configuration: configuration, delegate: delegate, delegateQueue: nil)
        active?.session.finishTasksAndInvalidate()
        active = (port, session)
        return session
    }
}
