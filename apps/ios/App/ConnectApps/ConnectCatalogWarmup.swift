import PalConnect

extension ConnectionModel {
    func warmConnectCatalog() {
        let store = ConnectCatalogStore(
            surfaces: surfaces, service: ConnectAppsService(rpc: ConnectionRPC(model: self), profile: nil), profile: nil
        )
        Task {
            _ = await store.restored()
            _ = try? await store.refreshed()
        }
    }
}
