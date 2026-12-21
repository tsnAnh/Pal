import PalConnect

extension ConnectionModel {
    func warmConnectCatalog(refresh: Bool) {
        connectCatalogWarmup.warm(refresh: refresh)
    }

    func connectCatalogStore(profile: String?) -> ConnectCatalogStore {
        ConnectCatalogStore(
            surfaces: surfaces, service: ConnectAppsService(rpc: ConnectionRPC(model: self), profile: profile), profile: profile,
            account: { [unowned self] in accountKey }
        )
    }
}
