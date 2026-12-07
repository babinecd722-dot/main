import Foundation

/// A loopback listener belongs to the current process. The port and the RFC 1929 credential
/// stay in memory, so app extensions and callers reading the preferences cannot use it.
public enum AorusLocalSOCKS {
    private final class Endpoint: @unchecked Sendable {
        let lock = NSLock()
        var port: UInt16?
    }

    private static let endpoint = Endpoint()

    public static let credentials: (username: String, password: String) = {
        var random = SystemRandomNumberGenerator()
        let key = (0..<32).map { _ in UInt8.random(in: .min ... .max, using: &random) }
        return ("aorus", Data(key).base64EncodedString())
    }()

    public static var port: UInt16? {
        endpoint.lock.lock()
        defer { endpoint.lock.unlock() }
        return endpoint.port
    }

    public static func publish(port: UInt16?) {
        endpoint.lock.lock()
        endpoint.port = port
        endpoint.lock.unlock()
    }

    public static var authenticationRequest: Data {
        let username = credentials.username.utf8
        let password = credentials.password.utf8
        var request = Data([0x01, UInt8(username.count)])
        request.append(contentsOf: username)
        request.append(UInt8(password.count))
        request.append(contentsOf: password)
        return request
    }
}
