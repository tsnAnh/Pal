import PalChat
import SwiftUI

extension Optional where Wrapped == TextSelection {
    /// A selected range, not a caret, opens nothing. The selection only follows the text while the field
    /// is being edited: a draft set from outside it (restore, dictation, a host) leaves it at the old
    /// caret, so without focus, or before any selection, the caret counts as being at the end.
    func slashTrigger(in text: String, focused: Bool) -> SlashTrigger? {
        guard focused, let selection = self else { return SlashCatalog.trigger(in: text) }
        guard case .selection(let range) = selection.indices, range.isEmpty, range.lowerBound <= text.endIndex else { return nil }
        return SlashCatalog.trigger(in: text, cursor: range.lowerBound)
    }
}

extension TextSelection {
    init(after edit: SlashEdit) {
        self.init(insertionPoint: edit.draft.index(edit.draft.startIndex, offsetBy: edit.cursor))
    }
}
