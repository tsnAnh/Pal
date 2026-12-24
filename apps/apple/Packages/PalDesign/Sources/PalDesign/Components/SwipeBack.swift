#if os(iOS)
import SwiftUI
import UIKit

struct SwipeBackEnabler: UIViewControllerRepresentable {
    func makeUIViewController(context: Context) -> Anchor { Anchor() }
    func updateUIViewController(_ controller: Anchor, context: Context) {}

    final class Anchor: UIViewController, UIGestureRecognizerDelegate {
        private var claimed: [(recognizer: UIGestureRecognizer, previous: UIGestureRecognizerDelegate?)] = []

        override func viewWillAppear(_ animated: Bool) {
            super.viewWillAppear(animated)
            guard claimed.isEmpty, let navigation = navigationController else { return }
            var recognizers: [UIGestureRecognizer?] = [navigation.interactivePopGestureRecognizer]
            if #available(iOS 26, *) { recognizers.append(navigation.interactiveContentPopGestureRecognizer) }
            for case let recognizer? in recognizers {
                claimed.append((recognizer, recognizer.delegate))
                recognizer.delegate = self
            }
        }

        override func viewDidDisappear(_ animated: Bool) {
            super.viewDidDisappear(animated)
            for entry in claimed where entry.recognizer.delegate === self { entry.recognizer.delegate = entry.previous }
            claimed.removeAll()
        }

        func gestureRecognizerShouldBegin(_ gestureRecognizer: UIGestureRecognizer) -> Bool {
            (navigationController?.viewControllers.count ?? 0) > 1
        }
    }
}
#endif
