#if os(iOS)
import PalChat
import SwiftUI
import UniformTypeIdentifiers

extension View {
    func attachmentDropTarget(targeting: DropTargeting, intake: @escaping IntakeHandler) -> some View {
        onDrop(of: [.item], delegate: AttachmentDropDelegate(targeting: targeting, intake: intake))
    }
}

private struct AttachmentDropDelegate: DropDelegate {
    let targeting: DropTargeting
    let intake: IntakeHandler

    private static let destination = "AttachmentDropDelegate"

    func validateDrop(info: DropInfo) -> Bool {
        let items = Self.items(of: info)
        let accepted = DropSource.acceptsDrag(items: items)
        DropTrace.note(
            "validate", items: items, destination: Self.destination,
            verdict: accepted ? "accept" : "refuse", refusal: accepted ? nil : DropSource.refusal(items: items)
        )
        return accepted
    }

    func dropEntered(info: DropInfo) {
        DropTrace.reset()
        let items = Self.items(of: info)
        guard DropSource.acceptsDrag(items: items) else { return }
        targeting.itemCount = max(1, items.count)
        targeting.isTargeted = true
    }

    func dropUpdated(info: DropInfo) -> DropProposal? {
        DropProposal(operation: DropSource.acceptsDrag(items: Self.items(of: info)) ? .copy : .cancel)
    }

    func dropExited(info: DropInfo) {
        DropTrace.reset()
        targeting.isTargeted = false
    }

    func performDrop(info: DropInfo) -> Bool {
        targeting.isTargeted = false
        DropTrace.reset()
        return AttachmentIntake.receive(info.itemProviders(for: [.item]), intake: intake)
    }

    private static func items(of info: DropInfo) -> [[String]] {
        info.itemProviders(for: [.item]).map(\.registeredTypeIdentifiers)
    }
}
#endif
