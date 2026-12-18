import Foundation

public enum RealPath {
    public static func resolve(_ path: String) -> String {
        if let resolved = canonical(path) { return resolved }
        let url = URL(fileURLWithPath: path)
        guard let directory = canonical(url.deletingLastPathComponent().path) else { return path }
        return directory + "/" + url.lastPathComponent
    }

    private static func canonical(_ path: String) -> String? {
        guard let buffer = realpath(path, nil) else { return nil }
        defer { free(buffer) }
        return String(cString: buffer)
    }
}
