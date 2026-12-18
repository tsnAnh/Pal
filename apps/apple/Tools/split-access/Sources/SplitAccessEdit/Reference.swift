public struct Reference: Codable, Hashable, Comparable, Sendable {
    public var file: String
    public var line: Int
    public var column: Int
    public var symbol: String
    public var usr: String
    public var kind: String
    public var defFile: String
    public var defLine: Int
    public var defColumn: Int
    public var defContainer: String

    public init(
        file: String, line: Int, column: Int, symbol: String, usr: String, kind: String,
        defFile: String, defLine: Int, defColumn: Int, defContainer: String = ""
    ) {
        self.file = file
        self.line = line
        self.column = column
        self.symbol = symbol
        self.usr = usr
        self.kind = kind
        self.defFile = defFile
        self.defLine = defLine
        self.defColumn = defColumn
        self.defContainer = defContainer
    }

    enum CodingKeys: String, CodingKey {
        case file, line, column, symbol, usr, kind
        case defFile = "def_file"
        case defLine = "def_line"
        case defColumn = "def_column"
        case defContainer = "def_container"
    }

    public static func < (lhs: Reference, rhs: Reference) -> Bool {
        (lhs.file, lhs.line, lhs.column, lhs.usr, lhs.defFile, lhs.defLine)
            < (rhs.file, rhs.line, rhs.column, rhs.usr, rhs.defFile, rhs.defLine)
    }
}
