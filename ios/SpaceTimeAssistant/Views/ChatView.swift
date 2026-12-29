import SwiftUI

struct ChatView: View {
    @Environment(AppState.self) private var appState
    @State private var draftMessage = ""

    private let quickPrompts = [
        "Plan my day & check conflicts",
        "When do I need to leave next?",
        "What tasks can I do here?",
        "Sync Google Calendar & TickTick",
    ]

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                if let next = appState.overview?.nextDeparture {
                    NextDepartureMiniBar(plan: next)
                }

                ScrollViewReader { proxy in
                    ScrollView {
                        LazyVStack(alignment: .leading, spacing: 12) {
                            if appState.messages.isEmpty {
                                EmptyChatWelcomeView(quickPrompts: quickPrompts) { prompt in
                                    Task { await appState.sendChatMessage(prompt) }
                                }
                            } else {
                                ForEach(appState.messages) { msg in
                                    ChatBubbleRow(bubble: msg)
                                        .id(msg.id)
                                }
                            }

                            if appState.isSendingChat {
                                HStack(spacing: 8) {
                                    ProgressView()
                                    Text("STA is evaluating your space-time state…")
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                                .padding(.horizontal)
                                .id("typing-indicator")
                            }
                        }
                        .padding()
                    }
                    .scrollDismissesKeyboard(.interactively)
                    .onChange(of: appState.messages.count) { _, _ in
                        if let last = appState.messages.last {
                            withAnimation {
                                proxy.scrollTo(last.id, anchor: .bottom)
                            }
                        }
                    }
                }

                Divider()

                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 8) {
                        ForEach(quickPrompts, id: \.self) { prompt in
                            Button(prompt) {
                                Task { await appState.sendChatMessage(prompt) }
                            }
                            .font(.caption)
                            .buttonStyle(.bordered)
                            .controlSize(.small)
                        }
                    }
                    .padding(.horizontal)
                    .padding(.top, 8)
                }

                HStack(spacing: 10) {
                    TextField("Tell STA what you need to do or where to be…", text: $draftMessage, axis: .vertical)
                        .textFieldStyle(.roundedBorder)
                        .lineLimit(1 ... 4)

                    Button {
                        let text = draftMessage
                        draftMessage = ""
                        Task { await appState.sendChatMessage(text) }
                    } label: {
                        Image(systemName: "arrow.up.circle.fill")
                            .font(.title2)
                    }
                    .disabled(draftMessage.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || appState.isSendingChat)
                }
                .padding()
            }
            .navigationTitle("STA Agent")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    HStack(spacing: 6) {
                        Circle()
                            .fill(appState.isConnected ? Color.green : Color.red)
                            .frame(width: 8, height: 8)
                        Button {
                            Task { await appState.refreshAll() }
                        } label: {
                            Image(systemName: "arrow.clockwise")
                        }
                    }
                }
            }
        }
    }
}

private struct NextDepartureMiniBar: View {
    let plan: DeparturePlanDTO

    private var tint: Color {
        switch plan.urgency {
        case "running_late": return .red
        case "leave_now": return .orange
        case "heads_up": return .yellow
        case "at_destination": return .green
        default: return .blue
        }
    }

    var body: some View {
        HStack(spacing: 10) {
            Image(systemName: "figure.walk.departure")
                .foregroundStyle(tint)
            VStack(alignment: .leading, spacing: 2) {
                Text(plan.commitment.title)
                    .font(.caption.bold())
                    .lineLimit(1)
                Text("\(plan.countdownSummary) · \(plan.destinationName) (\(plan.travelMinutes)m)")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            Spacer()
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .background(tint.opacity(0.12))
    }
}

private struct EmptyChatWelcomeView: View {
    let quickPrompts: [String]
    let onSelect: (String) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Label("Space-Time Assistant", systemImage: "location.north.line.fill")
                .font(.title3.bold())
            Text("Chat with STA to schedule commitments, add untimed place errands (\"Remind me at Trader Joe's to buy eggs\"), resolve travel conflicts, or sync Google Calendar & TickTick.")
                .font(.subheadline)
                .foregroundStyle(.secondary)

            VStack(alignment: .leading, spacing: 8) {
                ForEach(quickPrompts, id: \.self) { prompt in
                    Button {
                        onSelect(prompt)
                    } label: {
                        HStack {
                            Text(prompt)
                            Spacer()
                            Image(systemName: "arrow.right")
                        }
                        .padding(10)
                        .background(.secondary.opacity(0.1), in: RoundedRectangle(cornerRadius: 10))
                    }
                    .buttonStyle(.plain)
                }
            }
        }
        .padding(.vertical, 20)
    }
}

private struct ChatBubbleRow: View {
    let bubble: LocalChatBubble

    private var isUser: Bool { bubble.role == "user" }

    var body: some View {
        HStack {
            if isUser { Spacer(minLength: 40) }
            VStack(alignment: isUser ? .trailing : .leading, spacing: 6) {
                Text(bubble.content)
                    .font(.body)
                    .padding(12)
                    .background(
                        isUser ? Color.accentColor : Color.secondary.opacity(0.15),
                        in: RoundedRectangle(cornerRadius: 14)
                    )
                    .foregroundStyle(isUser ? .white : .primary)

                if !bubble.toolTraces.isEmpty {
                    ForEach(bubble.toolTraces) { trace in
                        Label("\(trace.tool): \(trace.resultSummary)", systemImage: "wrench.and.screwdriver")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
                }

                if !bubble.conflicts.isEmpty {
                    ForEach(bubble.conflicts) { conflict in
                        Label(conflict.summary, systemImage: "exclamationmark.triangle.fill")
                            .font(.caption)
                            .foregroundStyle(.orange)
                            .padding(8)
                            .background(Color.orange.opacity(0.12), in: RoundedRectangle(cornerRadius: 8))
                    }
                }
            }
            if !isUser { Spacer(minLength: 40) }
        }
    }
}
