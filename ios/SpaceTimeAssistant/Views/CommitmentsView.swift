import MapKit
import SwiftUI

struct CommitmentsView: View {
    @Environment(AppState.self) private var appState
    @State private var selectedSection = 0 // 0 = Timeline, 1 = Space-Only (At a Place)
    @State private var showingAddSheet = false

    var body: some View {
        NavigationStack {
            List {
                if let next = appState.overview?.nextDeparture {
                    Section("Next Departure") {
                        DepartureHeroCard(plan: next)
                    }
                }

                if let conflicts = appState.overview?.conflicts, !conflicts.isEmpty {
                    Section("Space-Time Conflicts (\(conflicts.count))") {
                        ForEach(conflicts) { conflict in
                            VStack(alignment: .leading, spacing: 6) {
                                Label(
                                    conflict.conflictType == "time_overlap" ? "Time Overlap" : "Transit Conflict",
                                    systemImage: "exclamationmark.triangle.fill"
                                )
                                .font(.caption.bold())
                                .foregroundStyle(conflict.severity == "critical" ? .red : .orange)
                                Text(conflict.summary)
                                    .font(.subheadline)
                                Button("Resolve with STA") {
                                    appState.selectedTab = .chat
                                    Task {
                                        await appState.sendChatMessage("Help me resolve this conflict: \(conflict.summary)")
                                    }
                                }
                                .font(.caption)
                                .buttonStyle(.bordered)
                            }
                            .padding(.vertical, 4)
                        }
                    }
                }

                Section {
                    Picker("View", selection: $selectedSection) {
                        Text("Scheduled").tag(0)
                        Text("At a Place").tag(1)
                    }
                    .pickerStyle(.segmented)
                    .listRowBackground(Color.clear)
                    .listRowInsets(EdgeInsets())
                }

                if selectedSection == 0 {
                    scheduledSections
                } else {
                    spaceOnlySections
                }
            }
            .navigationTitle("Space-Time")
            .refreshable {
                await appState.refreshSchedule()
            }
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        showingAddSheet = true
                    } label: {
                        Image(systemName: "plus")
                    }
                }
            }
            .sheet(isPresented: $showingAddSheet) {
                AddCommitmentSheet()
            }
        }
    }

    @ViewBuilder
    private var scheduledSections: some View {
        let upcoming = appState.overview?.upcomingCommitments ?? []
        if upcoming.isEmpty {
            ContentUnavailableView(
                "No Upcoming Scheduled Commitments",
                systemImage: "calendar",
                description: Text("Add one with +, chat with STA, or connect Google Calendar & TickTick in Settings.")
            )
        } else {
            Section("Upcoming (\(upcoming.count))") {
                ForEach(upcoming) { item in
                    CommitmentRow(commitment: item) {
                        Task { await appState.completeCommitment(item) }
                    }
                }
            }
        }
    }

    @ViewBuilder
    private var spaceOnlySections: some View {
        let currentItems = appState.overview?.currentPlaceCommitments ?? []
        let allSpace = appState.overview?.spaceOnlyCommitments ?? []

        if !currentItems.isEmpty, let placeName = appState.overview?.location?.currentPlace?.name {
            Section("Available Right Here — \(placeName)") {
                ForEach(currentItems) { item in
                    CommitmentRow(commitment: item) {
                        Task { await appState.completeCommitment(item) }
                    }
                }
            }
        }

        if allSpace.isEmpty {
            ContentUnavailableView(
                "No Place-Bound Errands",
                systemImage: "mappin.and.ellipse",
                description: Text("Create untimed tasks tied to a Place — STA will notify you when you arrive.")
            )
        } else {
            Section("All Space-Only Commitments (\(allSpace.count))") {
                ForEach(allSpace) { item in
                    CommitmentRow(commitment: item) {
                        Task { await appState.completeCommitment(item) }
                    }
                }
            }
        }
    }
}

private struct DepartureHeroCard: View {
    let plan: DeparturePlanDTO

    private var badgeColor: Color {
        switch plan.urgency {
        case "running_late": return .red
        case "leave_now": return .orange
        case "heads_up": return .yellow
        case "at_destination": return .green
        default: return .blue
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(plan.countdownSummary)
                    .font(.headline)
                    .foregroundStyle(badgeColor)
                Spacer()
                Text(plan.commitment.travelMode.capitalized)
                    .font(.caption.bold())
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(badgeColor.opacity(0.15), in: Capsule())
            }

            Text(plan.commitment.title)
                .font(.title3.bold())

            Label(plan.destinationName, systemImage: "mappin.circle.fill")
                .font(.subheadline)
                .foregroundStyle(.secondary)

            HStack(spacing: 16) {
                Label("~\(plan.travelMinutes) min travel", systemImage: "car.fill")
                Label("Leave \(plan.leaveBy.formatted(date: .omitted, time: .shortened))", systemImage: "clock")
            }
            .font(.caption)
            .foregroundStyle(.secondary)

            Button {
                let item = MKMapItem(
                    placemark: MKPlacemark(
                        coordinate: CLLocationCoordinate2D(
                            latitude: plan.destinationLat,
                            longitude: plan.destinationLon
                        )
                    )
                )
                item.name = plan.destinationName
                item.openInMaps()
            } label: {
                Label("Open Directions in Maps", systemImage: "map")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent)
            .controlSize(.small)
            .padding(.top, 4)
        }
        .padding(.vertical, 6)
    }
}

private struct CommitmentRow: View {
    let commitment: CommitmentDTO
    let onComplete: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Button(action: onComplete) {
                Image(systemName: commitment.status == "completed" ? "checkmark.circle.fill" : "circle")
                    .font(.title3)
                    .foregroundStyle(.secondary)
            }
            .buttonStyle(.plain)

            VStack(alignment: .leading, spacing: 4) {
                Text(commitment.title)
                    .font(.headline)
                HStack(spacing: 10) {
                    Label(commitment.locationLabel, systemImage: commitment.isVirtual ? "video" : "mappin")
                    if let start = commitment.startAt {
                        Label(start.formatted(date: .abbreviated, time: .shortened), systemImage: "clock")
                    } else if commitment.timeMode == "none" {
                        Label("Anytime at place", systemImage: "sparkles")
                    }
                }
                .font(.caption)
                .foregroundStyle(.secondary)
            }

            Spacer()

            Text(commitment.sourceType.replacingOccurrences(of: "_", with: " "))
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
        .padding(.vertical, 4)
    }
}

private struct AddCommitmentSheet: View {
    @Environment(AppState.self) private var appState
    @Environment(\.dismiss) private var dismiss

    @State private var title = ""
    @State private var timeMode = "fixed"
    @State private var startAt = Date().addingTimeInterval(3600)
    @State private var selectedPlaceId: String = ""
    @State private var rawLocation = ""
    @State private var travelMode = "driving"

    var body: some View {
        NavigationStack {
            Form {
                Section("Commitment") {
                    TextField("Title", text: $title)
                    Picker("Type", selection: $timeMode) {
                        Text("Scheduled (Fixed Time)").tag("fixed")
                        Text("At a Place (Anytime)").tag("none")
                    }
                    if timeMode == "fixed" {
                        DatePicker("Starts", selection: $startAt)
                    }
                }

                Section("Location") {
                    Picker("Designated Place", selection: $selectedPlaceId) {
                        Text("None / Custom").tag("")
                        ForEach(appState.places) { place in
                            Text(place.name).tag(place.id)
                        }
                    }
                    if selectedPlaceId.isEmpty {
                        TextField("Address or venue (optional)", text: $rawLocation)
                    }
                    Picker("Travel Mode", selection: $travelMode) {
                        Text("Driving").tag("driving")
                        Text("Walking").tag("walking")
                        Text("Transit").tag("transit")
                        Text("Cycling").tag("cycling")
                    }
                }
            }
            .navigationTitle("New Commitment")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        Task {
                            await appState.createCommitment(
                                title: title,
                                timeMode: timeMode,
                                startAt: timeMode == "fixed" ? startAt : nil,
                                placeId: selectedPlaceId.isEmpty ? nil : selectedPlaceId,
                                rawLocation: rawLocation,
                                travelMode: travelMode
                            )
                            dismiss()
                        }
                    }
                    .disabled(title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
            }
        }
    }
}
