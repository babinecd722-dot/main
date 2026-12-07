import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif
import AorusGram

/// Response limits apply while bytes arrive, including chunked responses.
final class AorusPluginHTTPTransport: NSObject, URLSessionDataDelegate, @unchecked Sendable {
    typealias Completion = (Result<(Data, HTTPURLResponse), Error>) -> Void
    private struct Pending {
        let pluginId: String
        let task: URLSessionDataTask
        let scope: AorusPluginNetworkScope
        let limit: Int
        let completion: Completion
        var data = Data()
        var response: HTTPURLResponse?
        var redirects = 0
        var failure: Error?
    }
    private let lock = NSLock()
    private var pending: [ObjectIdentifier: Pending] = [:]
    private var waiting: [UUID: (pluginId: String, completion: Completion)] = [:]
    private var sessions: AorusPluginHTTPSession!

    private func makeSessions() -> AorusPluginHTTPSession {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.httpCookieAcceptPolicy = .never
        configuration.httpShouldSetCookies = false
        configuration.httpCookieStorage = nil
        configuration.urlCredentialStorage = nil
        configuration.urlCache = nil
        return AorusPluginHTTPSession(configuration: configuration, delegate: self)
    }
    override init() {
        super.init()
        sessions = makeSessions()
    }
    static func publicHost(_ host: String) -> Bool {
        !AorusPluginSandbox.isBlocked(host: host) && AorusPluginSandbox.hostResolvesPublicly(host)
    }
    func load(pluginId: String, request: URLRequest, scope: AorusPluginNetworkScope, limit: Int, completion: @escaping Completion) {
        let requestId = UUID()
        lock.lock()
        waiting[requestId] = (pluginId, completion)
        lock.unlock()
        sessions.get { [weak self] session in
            guard let self else { return }
            self.lock.lock()
            guard let requestState = self.waiting.removeValue(forKey: requestId) else {
                self.lock.unlock()
                return
            }
            guard let session else {
                self.lock.unlock()
                requestState.completion(.failure(AorusPluginRequestError("Protected network transport unavailable")))
                return
            }
            let task = session.dataTask(with: request)
            self.pending[ObjectIdentifier(task)] = Pending(pluginId: pluginId, task: task, scope: scope, limit: limit, completion: requestState.completion)
            self.lock.unlock()
            task.resume()
        }
    }
    func cancelAll(pluginId: String) {
        lock.lock()
        let mine = pending.filter { $0.value.pluginId == pluginId }
        let waitingRequests = waiting.filter { $0.value.pluginId == pluginId }
        for id in mine.keys { pending.removeValue(forKey: id) }
        for id in waitingRequests.keys { waiting.removeValue(forKey: id) }
        lock.unlock()
        let failure = AorusPluginRequestError("HTTP request cancelled")
        for item in waitingRequests.values { item.completion(.failure(failure)) }
        for item in mine.values {
            item.task.cancel()
            item.completion(.failure(failure))
        }
    }
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        lock.lock()
        guard var item = pending[ObjectIdentifier(task)] else { lock.unlock(); completionHandler(nil); return }
        item.redirects += 1
        pending[ObjectIdentifier(task)] = item
        lock.unlock()
        if item.scope.redirects == "manual" { completionHandler(nil); return }
        guard item.redirects <= 5, let from = response.url, let to = request.url,
              item.scope.allowsRedirect(from: from, to: to, publicHost: Self.publicHost) else {
            fail(task, "Redirect target is outside the network profile")
            completionHandler(nil)
            return
        }
        var sanitized = request
        if AorusPluginNetworkScope.origin(from) != AorusPluginNetworkScope.origin(to) {
            // Custom headers can carry credentials too; only representation headers
            // survive an origin change.
            for name in sanitized.allHTTPHeaderFields?.keys ?? Dictionary<String, String>().keys {
                if !["accept", "accept-language", "content-type", "user-agent"].contains(name.lowercased()) {
                    sanitized.setValue(nil, forHTTPHeaderField: name)
                }
            }
        }
        completionHandler(sanitized)
    }
    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse,
                    completionHandler: @escaping (URLSession.ResponseDisposition) -> Void) {
        lock.lock()
        guard var item = pending[ObjectIdentifier(dataTask)], let response = response as? HTTPURLResponse else {
            lock.unlock(); completionHandler(.cancel); return
        }
        if response.expectedContentLength > Int64(item.limit) {
            item.failure = AorusPluginRequestError("HTTP response is too large")
            pending[ObjectIdentifier(dataTask)] = item
            lock.unlock(); completionHandler(.cancel); return
        }
        item.response = response
        pending[ObjectIdentifier(dataTask)] = item
        lock.unlock()
        completionHandler(.allow)
    }
    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        let id = ObjectIdentifier(dataTask)
        lock.lock()
        // Only the numbers are read here: taking a copy of the pending item kept a second
        // reference to its buffer, so each append copied everything received so far.
        guard let state = pending[id].map({ (received: $0.data.count, limit: $0.limit, failed: $0.failure != nil) }),
              !state.failed else { lock.unlock(); return }
        if data.count > state.limit - state.received {
            pending[id]?.failure = AorusPluginRequestError("HTTP response is too large")
            lock.unlock()
            dataTask.cancel()
            return
        }
        // Appended in place, in the dictionary's own storage.
        pending[id]?.data.append(data)
        lock.unlock()
    }
    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        lock.lock()
        let item = pending.removeValue(forKey: ObjectIdentifier(task))
        lock.unlock()
        guard let item else { return }
        if let error = item.failure ?? error { item.completion(.failure(error)) }
        else if let response = item.response { item.completion(.success((item.data, response))) }
        else { item.completion(.failure(AorusPluginRequestError("No HTTP response"))) }
    }
    private func fail(_ task: URLSessionTask, _ message: String) {
        lock.lock()
        if var item = pending[ObjectIdentifier(task)] {
            item.failure = AorusPluginRequestError(message)
            pending[ObjectIdentifier(task)] = item
        }
        lock.unlock()
    }
}
