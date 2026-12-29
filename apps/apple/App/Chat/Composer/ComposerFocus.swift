import Foundation
import SwiftUI

@MainActor
protocol ComposerFocusTarget: AnyObject {
    var isComposerInWindow: Bool { get }
    var isComposerFocused: Bool { get }
    func moveComposerFocus(_ focused: Bool)
}

@MainActor
final class ComposerFocus {
    private weak var target: (any ComposerFocusTarget)?
    private var binding: Binding<Bool>
    private var settled = false
    private var request: Bool?

    init(target: any ComposerFocusTarget, binding: Binding<Bool>) {
        self.target = target
        self.binding = binding
    }

    func update(_ new: Binding<Bool>) {
        binding = new
        let wanted = new.wrappedValue
        guard let target, wanted != settled else { return }
        settled = wanted
        request = wanted == target.isComposerFocused ? nil : wanted
        if request != nil { reconcileNextTurn() }
    }

    func responderChanged() {
        request = nil
        reconcileNextTurn()
    }

    func windowChanged() {
        if target?.isComposerInWindow == true { reconcileNextTurn() }
    }

    private func reconcileNextTurn() {
        DispatchQueue.main.async { [weak self] in self?.reconcile() }
    }

    private func reconcile() {
        guard let target else { return }
        if let wanted = request {
            guard target.isComposerInWindow else { return }
            request = nil
            if binding.wrappedValue == wanted, target.isComposerFocused != wanted { target.moveComposerFocus(wanted) }
        }
        let actual = target.isComposerFocused
        guard actual != settled else { return }
        settled = actual
        if binding.wrappedValue != actual { binding.wrappedValue = actual }
    }
}
