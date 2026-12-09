import PalChat
import SwiftUI

extension Optional where Wrapped == TextSelection {
    /// A selected range, not a caret, opens nothing; no selection yet means the caret is at the end.
    func slashTrigger(in text: String) -> SlashTrigger? {
        guard let selection = self else { return SlashCatalog.trigger(in: text) }
        guard case .selection(let range) = selection.indices, range.isEmpty, range.lowerBound <= text.endIndex else { return nil }
        return SlashCatalog.trigger(in: text, cursor: range.lowerBound)
    }
}

extension TextSelection {
    init(after edit: SlashEdit) {
        self.init(insertionPoint: edit.draft.index(edit.draft.startIndex, offsetBy: edit.cursor))
    }
}
