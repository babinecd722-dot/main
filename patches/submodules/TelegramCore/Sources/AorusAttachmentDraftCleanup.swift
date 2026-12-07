import Foundation
import Postbox
import SwiftSignalKit

/// Painting and capture files stay alive until MediaBox finishes creating outgoing media.
/// A lease survives a process restart; cleanup belongs to the account's lifetime.
public enum AorusAttachmentDraftCleanup {
    private struct Lease: Codable { let resourceIds: [String] }
    private static let queue = DispatchQueue(label: "com.aorusgram.attachment-draft-cleanup", qos: .utility)
    private static var watchers: [String: UUID] = [:]

    public static func discard(accountBasePath: String, draft: AorusAttachmentDraft) {
        guard let directory = draft.directoryURL(accountBasePath: accountBasePath) else { return }
        queue.async {
            guard Self.watchers[directory.path] == nil,
                  !FileManager.default.fileExists(atPath: directory.appendingPathComponent("outgoing-lease.json").path) else { return }
            try? FileManager.default.removeItem(at: directory)
        }
    }

    public static func track(account: Account, draft: AorusAttachmentDraft, resources: [MediaResource]) {
        guard !resources.isEmpty, let directory = draft.directoryURL(accountBasePath: account.basePath) else { return }
        let resourceIds = Set(resources.map { $0.id.stringRepresentation })
        queue.async { [weak account] in
            guard let account else { return }
            let url = directory.appendingPathComponent("outgoing-lease.json")
            let previous = (try? Data(contentsOf: url)).flatMap { try? JSONDecoder().decode(Lease.self, from: $0) }
            let lease = Lease(resourceIds: resourceIds.union(previous?.resourceIds ?? []).sorted())
            if let data = try? JSONEncoder().encode(lease) {
                try? data.write(to: url, options: .atomic)
            }
            self.watch(account: account, directory: directory, lease: lease)
        }
    }

    public static func resume(account: Account) {
        let root = URL(fileURLWithPath: account.basePath).appendingPathComponent("attachment-drafts-v1", isDirectory: true)
        queue.async { [weak account] in
            guard let account, let directories = try? FileManager.default.contentsOfDirectory(at: root, includingPropertiesForKeys: nil) else { return }
            for directory in directories where UUID(uuidString: directory.lastPathComponent) != nil {
                guard Self.watchers[directory.path] == nil,
                      let data = try? Data(contentsOf: directory.appendingPathComponent("outgoing-lease.json")),
                      let lease = try? JSONDecoder().decode(Lease.self, from: data),
                      !lease.resourceIds.isEmpty else { continue }
                self.watch(account: account, directory: directory, lease: lease)
            }
        }
    }

    private static func watch(account: Account, directory: URL, lease: Lease) {
        let key = directory.path
        let token = UUID()
        watchers[key] = token
        let signals = lease.resourceIds.map { account.postbox.mediaBox.resourceData(id: MediaResourceId($0)) }
        let subscription = (combineLatest(signals)
        |> filter { $0.allSatisfy { $0.complete } }
        |> take(1)).start(next: { [weak account] _ in
            Self.queue.async {
                guard Self.watchers[key] == token else { return }
                try? FileManager.default.removeItem(at: directory)
                Self.watchers.removeValue(forKey: key)
                account?.aorusSetAttachmentDraftCleanup(nil, key: key)
            }
        })
        account.aorusSetAttachmentDraftCleanup(ActionDisposable {
            subscription.dispose()
            Self.queue.async {
                if Self.watchers[key] == token {
                    Self.watchers.removeValue(forKey: key)
                }
            }
        }, key: key)
    }
}
