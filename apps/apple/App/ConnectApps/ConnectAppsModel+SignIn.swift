import PalConnect

extension ConnectAppsModel {
    func showsInline(_ controller: McpSignInController) -> Bool {
        controller.account == nil && openDetailsRoute?.appID == controller.app.id
    }

    var sheetSignIn: McpSignInController? {
        get { mcpSignIn.flatMap { showsInline($0) ? nil : $0 } }
        set { if newValue == nil { mcpSignIn = nil } }
    }
}
