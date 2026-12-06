extension Timeline {
    mutating func noteFormProvided(promptID: String, fieldIDs: Set<String>) {
        live.noteFormProvided(promptID: promptID, fieldIDs: fieldIDs)
    }
}
