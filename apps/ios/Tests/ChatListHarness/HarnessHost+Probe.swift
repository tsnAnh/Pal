import Foundation
import SwiftUI

#if os(macOS)
import AppKit
#else
import UIKit
#endif

@testable import Pal

extension HarnessHost {
    var backingPixel: Double {
        #if os(macOS)
        1 / max(1, inner.window.backingScaleFactor)
        #else
        1 / max(1, window.traitCollection.displayScale)
        #endif
    }

    var reducesMotion: Bool {
        #if os(macOS)
        NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
        #else
        UIAccessibility.isReduceMotionEnabled
        #endif
    }

    func waitForLabel(of identifier: String, containing expected: String) async throws -> String? {
        setAccessibility(true)
        var label: String?
        for _ in 0..<60 {
            try await Task.sleep(for: .seconds(Self.framePeriod))
            label = accessibilityNodes().first { $0.identifier == identifier }?.label
            if label?.contains(expected) == true { break }
        }
        return label
    }

    func accessibilityNodes() -> [AccessibilityNode] {
        var found: [AccessibilityNode] = []
        var seen = Set<ObjectIdentifier>()
        func visit(_ node: NSObject, depth: Int) {
            guard depth < 60, seen.insert(ObjectIdentifier(node)).inserted else { return }
            if let entry = describe(node) { found.append(entry) }
            for child in accessibilityChildren(of: node) { visit(child, depth: depth + 1) }
        }
        visit(root, depth: 0)
        return found
    }

    #if os(macOS)
    func collectViews(into sample: inout HarnessSample) {
        let flipped = root.isFlipped
        let height = Double(root.bounds.height)
        func span(_ rect: CGRect) -> HarnessSpan {
            flipped
                ? HarnessSpan(minY: Double(rect.minY), maxY: Double(rect.maxY))
                : HarnessSpan(minY: height - Double(rect.maxY), maxY: height - Double(rect.minY))
        }
        func walk(_ view: NSView) {
            if view.isHidden || view.alphaValue == 0 || (view.layer?.opacity ?? 1) == 0 { return }
            if let text = view as? NSTextView, let tag = HarnessTag.parse(text.string) {
                sample.rows[tag] = span(view.convert(view.bounds, to: root))
            }
            for sub in view.subviews { walk(sub) }
        }
        walk(root)
        guard let scrollView = inner.transcriptScrollView else { return }
        let clip = scrollView.contentView
        let frame = span(scrollView.convert(scrollView.bounds, to: root))
        let insets = scrollView.contentInsets
        sample.top = frame.minY + Double(insets.top)
        sample.bottom = frame.maxY - Double(insets.bottom)
        sample.offset = Double(clip.bounds.origin.y)
        sample.content = Double(scrollView.documentView?.frame.height ?? 0)
        sample.viewport = Double(clip.bounds.height)
        sample.topInset = Double(insets.top)
        sample.bottomInset = Double(insets.bottom)
        sample.hasScroll = true
    }

    func accessibilityChildren(of node: NSObject) -> [NSObject] {
        guard node.responds(to: Selector(("accessibilityChildren"))),
              let children = node.value(forKey: "accessibilityChildren") as? [Any] else { return [] }
        return children.compactMap { $0 as? NSObject }
    }

    func describe(_ node: NSObject) -> AccessibilityNode? {
        guard node.responds(to: Selector(("accessibilityFrame"))), let window = root.window else { return nil }
        let label = node.responds(to: Selector(("accessibilityLabel"))) ? node.value(forKey: "accessibilityLabel") as? String : nil
        let identifier = node.responds(to: Selector(("accessibilityIdentifier"))) ? node.value(forKey: "accessibilityIdentifier") as? String : nil
        guard label != nil || identifier != nil, let screen = (node.value(forKey: "accessibilityFrame") as? NSValue)?.rectValue else { return nil }
        let rect = root.convert(window.convertFromScreen(screen), from: nil)
        let flipped = root.isFlipped
        let height = Double(root.bounds.height)
        let span = flipped
            ? HarnessSpan(minY: Double(rect.minY), maxY: Double(rect.maxY))
            : HarnessSpan(minY: height - Double(rect.maxY), maxY: height - Double(rect.minY))
        return AccessibilityNode(node: node, label: label, identifier: identifier, span: span)
    }
    #else
    var transcriptScrollView: UIScrollView? {
        var best: UIScrollView?
        func walk(_ view: UIView) {
            if let scrollView = view as? UIScrollView, scrollView.bounds.width > 100,
               best.map({ scrollView.bounds.width * scrollView.bounds.height > $0.bounds.width * $0.bounds.height }) ?? true {
                best = scrollView
            }
            for sub in view.subviews { walk(sub) }
        }
        walk(root)
        return best
    }

    func isInvisible(_ view: UIView) -> Bool {
        view.isHidden || view.alpha < 0.01
    }

    func collectViews(into sample: inout HarnessSample) {
        func walk(_ view: UIView) {
            if isInvisible(view) { return }
            let text = (view as? UITextView)?.text ?? (view as? UILabel)?.text
            if let text, let tag = HarnessTag.parse(text) {
                let rect = view.convert(view.bounds, to: window)
                sample.rows[tag] = HarnessSpan(minY: Double(rect.minY), maxY: Double(rect.maxY))
            }
            for sub in view.subviews { walk(sub) }
        }
        walk(root)
        guard let scrollView = transcriptScrollView else { return }
        let frame = scrollView.convert(scrollView.bounds, to: window)
        let insets = scrollView.adjustedContentInset
        sample.top = Double(frame.minY + insets.top)
        sample.bottom = Double(frame.maxY - insets.bottom)
        sample.offset = Double(scrollView.contentOffset.y)
        sample.content = Double(scrollView.contentSize.height)
        sample.viewport = Double(scrollView.bounds.height)
        sample.topInset = Double(insets.top)
        sample.bottomInset = Double(insets.bottom)
        sample.hasScroll = true
    }

    func accessibilityChildren(of node: NSObject) -> [NSObject] {
        var result: [NSObject] = []
        if let elements = node.accessibilityElements {
            result += elements.compactMap { $0 as? NSObject }
        } else {
            let count = node.accessibilityElementCount()
            if count != NSNotFound, count > 0 {
                for index in 0..<count {
                    if let element = node.accessibilityElement(at: index) as? NSObject { result.append(element) }
                }
            }
        }
        if let view = node as? UIView, !isInvisible(view) { result += view.subviews }
        return result
    }

    func describe(_ node: NSObject) -> AccessibilityNode? {
        let label = node.accessibilityLabel
        var identifier: String?
        if node.responds(to: Selector(("accessibilityIdentifier"))) { identifier = node.value(forKey: "accessibilityIdentifier") as? String }
        guard label != nil || identifier != nil else { return nil }
        let screen = node.accessibilityFrame
        guard !screen.isEmpty else { return nil }
        let space = window.screen.coordinateSpace
        let rect = space.convert(screen, to: window)
        return AccessibilityNode(node: node, label: label, identifier: identifier, span: HarnessSpan(minY: Double(rect.minY), maxY: Double(rect.maxY)))
    }
    #endif
}
