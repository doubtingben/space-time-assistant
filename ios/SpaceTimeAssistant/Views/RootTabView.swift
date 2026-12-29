import SwiftUI

struct RootTabView: View {
    @Environment(AppState.self) private var appState

    var body: some View {
        @Bindable var state = appState

        VStack(spacing: 0) {
            if !appState.locationTracker.hasAlwaysPermission || !appState.notificationService.isAuthorized {
                PermissionBannerView()
            }

            TabView(selection: $state.selectedTab) {
                ChatView()
                    .tabItem {
                        Label("STA", systemImage: "sparkles.rectangle.stack")
                    }
                    .tag(AppTab.chat)

                CommitmentsView()
                    .tabItem {
                        Label("Schedule", systemImage: "calendar.badge.clock")
                    }
                    .tag(AppTab.schedule)

                PlacesView()
                    .tabItem {
                        Label("Places", systemImage: "location.viewfinder")
                    }
                    .tag(AppTab.places)

                SettingsView()
                    .tabItem {
                        Label("Settings", systemImage: "gearshape")
                    }
                    .tag(AppTab.settings)
            }
        }
    }
}

private struct PermissionBannerView: View {
    @Environment(AppState.self) private var appState

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: "location.fill.viewfinder")
                .foregroundStyle(.orange)
            VStack(alignment: .leading, spacing: 2) {
                Text("Active Tracking Setup")
                    .font(.caption.bold())
                Text("Enable Always Location & Notifications so STA knows when you need to move.")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
            Spacer()
            if !appState.locationTracker.hasAlwaysPermission {
                Button("Location") {
                    appState.locationTracker.requestPermissions()
                }
                .buttonStyle(.borderedProminent)
                .controlSize(.mini)
            } else if !appState.notificationService.isAuthorized {
                Button("Notify") {
                    Task { await appState.notificationService.requestAuthorization() }
                }
                .buttonStyle(.borderedProminent)
                .controlSize(.mini)
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .background(.ultraThinMaterial)
    }
}
