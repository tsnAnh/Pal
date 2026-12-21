import Foundation
import PalChat

@MainActor
protocol DropPayload {
    var typeIdentifiers: [String] { get }
    func fileURL() async -> URL?
    func data(identifier: String) async -> Data?
    func copiedFile(identifier: String) async -> (file: URL, directory: URL)?
}

func makeDropDirectory() throws -> URL {
    let directory = FileManager.default.temporaryDirectory.appending(path: "pal-drop-\(UUID().uuidString)", directoryHint: .isDirectory)
    try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    return directory
}

@MainActor
struct ProviderPayload: DropPayload {
    let provider: NSItemProvider

    var typeIdentifiers: [String] { provider.registeredTypeIdentifiers }

    func fileURL() async -> URL? {
        await withCheckedContinuation { continuation in
            _ = provider.loadObject(ofClass: URL.self) { url, _ in
                continuation.resume(returning: url?.isFileURL == true ? url : nil)
            }
        }
    }

    func data(identifier: String) async -> Data? {
        await withCheckedContinuation { continuation in
            _ = provider.loadDataRepresentation(forTypeIdentifier: identifier) { data, _ in
                continuation.resume(returning: data?.isEmpty == false ? data : nil)
            }
        }
    }

    func copiedFile(identifier: String) async -> (file: URL, directory: URL)? {
        await withCheckedContinuation { continuation in
            _ = provider.loadFileRepresentation(forTypeIdentifier: identifier) { url, _ in
                guard let url else { return continuation.resume(returning: nil) }
                do {
                    let directory = try makeDropDirectory()
                    let destination = directory.appending(path: url.lastPathComponent)
                    do {
                        try FileManager.default.copyItem(at: url, to: destination)
                        continuation.resume(returning: (destination, directory))
                    } catch {
                        try? FileManager.default.removeItem(at: directory)
                        continuation.resume(returning: nil)
                    }
                } catch {
                    continuation.resume(returning: nil)
                }
            }
        }
    }
}
