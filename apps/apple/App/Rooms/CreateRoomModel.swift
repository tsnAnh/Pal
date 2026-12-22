import Foundation
import PalBotProfile
import Observation

@MainActor
@Observable
final class CreateRoomModel {
    var name = ""
    private(set) var selected: [String] = []
    private(set) var isCreating = false
    private(set) var failure: String?

    private var pendingRoomID: String?
    private var pendingKey: String?

    var nameTooLong: Bool {
        name.trimmingCharacters(in: .whitespacesAndNewlines).count > RoomsService.maxNameLength
    }

    var canCreate: Bool {
        !isCreating && !nameTooLong && RoomRoster.sizeRange.contains(selected.count)
    }

    func autoName(roster: RosterModel) -> String? {
        guard selected.count >= RoomRoster.sizeRange.lowerBound else { return nil }
        return RoomRoster.effectiveName(typed: "", seats: seatList(roster: roster))
    }

    var isFull: Bool { selected.count >= RoomRoster.sizeRange.upperBound }

    struct Status: Equatable {
        let text: String
        let isError: Bool
    }

    var status: Status {
        if let failure { return Status(text: failure, isError: true) }
        if nameTooLong { return Status(text: Self.message(for: .invalidName), isError: true) }
        if isFull { return Status(text: String(localized: "A group holds up to 6 bots. Remove one to pick another."), isError: false) }
        return Status(text: String(localized: "Pick 2 to 6 bots"), isError: false)
    }

    private func seatList(roster: RosterModel) -> [RoomRoster.Seat] {
        selected.map { RoomRoster.Seat(profile: $0, displayName: roster.bot(named: $0)?.displayName) }
    }

    func toggle(_ profile: String) {
        if let index = selected.firstIndex(of: profile) {
            selected.remove(at: index)
        } else if selected.count < RoomRoster.sizeRange.upperBound {
            selected.append(profile)
        }
    }

    func create(in rooms: RoomsModel, roster: RosterModel) async -> Room? {
        guard canCreate, let service = rooms.service else { return nil }
        let seats = seatList(roster: roster)
        let effectiveName = RoomRoster.effectiveName(typed: name, seats: seats)
        let key = ([effectiveName] + selected).joined(separator: "\u{1F}")
        if pendingKey != key {
            pendingKey = key
            pendingRoomID = UUID().uuidString.lowercased()
        }
        guard let roomID = pendingRoomID else { return nil }
        isCreating = true
        failure = nil
        defer { isCreating = false }
        do {
            let room = try await service.create(
                roomID: roomID, name: effectiveName, seats: seats, seatable: rooms.capabilities?.seatableProfiles
            )
            pendingKey = nil
            pendingRoomID = nil
            rooms.apply(room)
            return room
        } catch let error as RoomError {
            failure = Self.message(for: error)
        } catch {
            failure = String(localized: "The group chat could not be created. Try again.")
        }
        return nil
    }

    private static func message(for error: RoomError) -> String {
        switch error {
        case .invalidRoster(.groupSize): String(localized: "Pick 2 to 6 bots")
        case .invalidRoster(.duplicateMember): String(localized: "Each bot can join a group chat only once.")
        case .invalidRoster(.notSeatable): String(localized: "One of these bots can't join a group chat.")
        case .invalidName: String(localized: "Choose a name up to 120 characters.")
        default: String(localized: "The group chat could not be created. Try again.")
        }
    }
}
