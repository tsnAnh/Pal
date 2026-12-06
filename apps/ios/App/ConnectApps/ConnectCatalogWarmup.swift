import PalConnect

extension ConnectionModel {
    func warmConnectCatalog(refresh: Bool) {
        connectCatalogWarmup.warm(refresh: refresh)
    }
}
