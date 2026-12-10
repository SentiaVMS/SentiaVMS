// Finestre visibili di un processo: «numero larghezza altezza titolo», una per riga (per screencapture -l).
import CoreGraphics
import Foundation

let pid = Int32(CommandLine.arguments[1])!
let all = CGWindowListCopyWindowInfo([.optionOnScreenOnly], kCGNullWindowID) as? [[String: Any]] ?? []
for w in all where (w[kCGWindowOwnerPID as String] as? Int32) == pid && (w[kCGWindowLayer as String] as? Int) == 0 {
    let b = w[kCGWindowBounds as String] as? [String: Any] ?? [:]
    print(w[kCGWindowNumber as String] as? Int ?? 0, Int(b["Width"] as? Double ?? 0), Int(b["Height"] as? Double ?? 0),
          w[kCGWindowName as String] as? String ?? "")
}
