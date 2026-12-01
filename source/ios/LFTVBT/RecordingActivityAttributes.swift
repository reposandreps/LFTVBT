#if os(iOS)
import ActivityKit
import Foundation

// Shared by the application and its native WidgetKit extension.
struct RecordingActivityAttributes: ActivityAttributes {
    struct ContentState: Codable, Hashable {
        let phase: String
        let startedAt: Date?
    }
    let exercise: String
}
#endif
