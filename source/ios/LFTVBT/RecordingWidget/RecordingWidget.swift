import ActivityKit
import SwiftUI
import WidgetKit

struct RecordingWidget: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: RecordingActivityAttributes.self) { context in
            HStack(spacing: 12) {
                VStack(alignment: .leading, spacing: 4) {
                    Text("LFTVBT").font(.headline.bold()).foregroundStyle(.cyan)
                    Text(context.attributes.exercise.isEmpty ? "Sensor capture" : context.attributes.exercise)
                        .font(.subheadline).lineLimit(1)
                    Text(context.isStale ? "Open LFTVBT to check recording" : context.state.phase)
                        .font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                if let start = context.state.startedAt, !context.isStale {
                    Text(start,style:.timer).font(.title2.monospacedDigit())
                }
            }.padding(14)
                .activityBackgroundTint(Color(red:0,green:28/255,blue:53/255))
                .activitySystemActionForegroundColor(.white)
        } dynamicIsland: { context in
            DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    Text("LFTVBT").font(.headline.bold()).foregroundStyle(.cyan)
                }
                DynamicIslandExpandedRegion(.trailing) {
                    if let start = context.state.startedAt, !context.isStale { Text(start,style:.timer).monospacedDigit() }
                }
                DynamicIslandExpandedRegion(.bottom) {
                    Text(context.isStale ? "Open app to check" : context.state.phase).font(.caption)
                }
            } compactLeading: {
                Image(systemName:"waveform.path").foregroundStyle(.cyan)
            } compactTrailing: {
                if let start = context.state.startedAt, !context.isStale { Text(start,style:.timer).monospacedDigit().frame(maxWidth:52) }
                else { Image(systemName:"waveform") }
            } minimal: {
                Image(systemName:"waveform.path").foregroundStyle(.cyan)
            }
        }
    }
}

@main struct LFTVBTRecordingWidgets: WidgetBundle {
    var body: some Widget { RecordingWidget() }
}
