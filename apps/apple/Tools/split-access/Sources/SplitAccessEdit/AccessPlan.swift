final class AccessPlan {
    let model: FileModel
    private(set) var edits: [TextEdit] = []
    private(set) var widened: [WidenedDecl] = []
    private(set) var problems: [String] = []
    private(set) var initSites: [Int] = []
    private var done = Set<Int>()

    init(model: FileModel) {
        self.model = model
    }

    func apply(_ resolution: Resolution, reason: String) {
        switch resolution {
        case .declaration(let site):
            widen(site, reason: reason)
        case .implicitInit(let site):
            widen(site, reason: reason)
            if !initSites.contains(site.id) { initSites.append(site.id) }
        case .missing:
            break
        }
    }

    func widen(_ site: Site, reason: String) {
        for member in model.chain(for: site) { widenOne(member, reason: reason) }
    }

    func problem(line: Int, _ message: String) {
        problems.append("\(model.path):\(line): \(message)")
    }

    func addEdit(_ edit: TextEdit) {
        edits.append(edit)
    }

    private func widenOne(_ site: Site, reason: String) {
        guard site.isModifiable, !isProtocolMember(site) else { return }
        let access = effectiveAccess(of: site)
        if access.isWideEnough { return }
        if access.isHidden {
            problem(line: site.line, "\(site.display) is \(access.rawValue) but \(reason)")
            return
        }
        guard done.insert(site.declOffset).inserted else { return }
        if let range = site.internalRange {
            edits.append(TextEdit(start: range.lowerBound, end: range.upperBound, text: "package"))
        } else {
            edits.append(.insert("package ", at: site.anchorOffset))
        }
        widened.append(WidenedDecl(file: model.path, line: site.line, decl: site.display))
    }

    private func isProtocolMember(_ site: Site) -> Bool {
        site.parent.map { model.sites[$0].kind == .protocolType } ?? false
    }

    private func effectiveAccess(of site: Site) -> AccessLevel {
        if let explicit = site.explicitAccess { return explicit }
        guard let parent = site.parent.map({ model.sites[$0] }), parent.kind == .extensionType else { return .internal }
        return parent.explicitAccess ?? .internal
    }
}
