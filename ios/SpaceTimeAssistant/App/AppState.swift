import Foundation
import Observation

struct LocalChatBubble: Identifiable, Hashable {
    let id: String
    let role: String
    let content: String
    let toolTraces: [ChatToolTraceDTO]
    let createdCommitments: [CommitmentDTO]
    let conflicts: [ConflictItemDTO]
    let timestamp: Date
}

enum AppTab: Hashable {
    case chat
    case schedule
    case places
    case settings
}

/// Root observable state shared across all STA tabs.
@MainActor
@Observable
final class AppState {
    private static let baseURLKey = "sta.backend.baseURL"
    private static let tokenAccount = "sta.api.token"

    var selectedTab: AppTab = .chat
    var backendURL: String
    var apiToken: String
    var isConnected: Bool = false
    var isLoading: Bool = false
    var errorBanner: String?
    var pairingStatusMessage: String?

    var overview: ScheduleOverviewDTO?
    var places: [PlaceDTO] = []
    var integrations: [IntegrationStatusDTO] = []
    var messages: [LocalChatBubble] = []
    var isSendingChat: Bool = false

    let apiClient: STAApiClient
    let locationTracker = LocationTracker()
    let notificationService = NotificationService()

    init() {
        let savedURL = UserDefaults.standard.string(forKey: Self.baseURLKey) ?? "http://localhost:8000"
        let savedToken = KeychainStore.load(account: Self.tokenAccount) ?? "dev-local-token"
        self.backendURL = savedURL
        self.apiToken = savedToken
        self.apiClient = STAApiClient(baseURLString: savedURL, apiToken: savedToken)

        locationTracker.configure(apiClient: apiClient)
        notificationService.configure(apiClient: apiClient)

        locationTracker.onIngestResult = { [weak self] result in
            guard let self else { return }
            if !result.triggeredAlerts.isEmpty {
                self.notificationService.surfaceBackendAlerts(result.triggeredAlerts)
            }
            Task { await self.refreshSchedule() }
        }
    }

    func saveConnectionSettings(url: String, token: String) async {
        backendURL = url.trimmingCharacters(in: .whitespacesAndNewlines)
        apiToken = token.trimmingCharacters(in: .whitespacesAndNewlines)
        UserDefaults.standard.set(backendURL, forKey: Self.baseURLKey)
        KeychainStore.save(apiToken, account: Self.tokenAccount)
        await apiClient.updateCredentials(baseURL: backendURL, token: apiToken)
        await refreshAll()
    }

    @discardableResult
    func applyPairingURL(_ url: URL) async -> Bool {
        guard url.scheme?.lowercased() == "sta",
              let host = url.host?.lowercased(),
              host == "configure" || host == "pair",
              let components = URLComponents(url: url, resolvingAgainstBaseURL: false),
              let items = components.queryItems
        else {
            return false
        }

        let parsedURL = items.first(where: { $0.name == "url" })?.value?
            .trimmingCharacters(in: .whitespacesAndNewlines)
        let parsedToken = items.first(where: { $0.name == "token" })?.value?
            .trimmingCharacters(in: .whitespacesAndNewlines)

        guard let newURL = parsedURL, !newURL.isEmpty else { return false }
        let newToken = (parsedToken?.isEmpty == false) ? parsedToken! : apiToken

        selectedTab = .settings
        await saveConnectionSettings(url: newURL, token: newToken)
        pairingStatusMessage = isConnected
            ? "Paired & connected to STA backend."
            : (errorBanner ?? "Saved settings, but couldn't reach backend.")
        return isConnected
    }

    func refreshAll() async {
        isLoading = true
        defer { isLoading = false }

        do {
            isConnected = try await apiClient.checkHealth()
            await refreshSchedule()
            await refreshPlaces()
            await refreshChatHistory()
            await refreshIntegrations()
            errorBanner = nil
        } catch {
            isConnected = false
            errorBanner = error.localizedDescription
        }
    }

    func refreshSchedule() async {
        do {
            let data = try await apiClient.fetchScheduleOverview()
            overview = data
            notificationService.syncLocalDepartureReminders(for: data.departurePlans)
            isConnected = true
        } catch {
            errorBanner = error.localizedDescription
        }
    }

    func refreshPlaces() async {
        do {
            let loaded = try await apiClient.fetchPlaces()
            places = loaded
            locationTracker.syncGeofences(for: loaded)
        } catch {
            errorBanner = error.localizedDescription
        }
    }

    func refreshIntegrations() async {
        do {
            integrations = try await apiClient.fetchIntegrations()
        } catch {
            // Keep existing state if temporarily offline
        }
    }

    func refreshChatHistory() async {
        do {
            let history = try await apiClient.fetchChatHistory()
            messages = history.map {
                LocalChatBubble(
                    id: $0.id,
                    role: $0.role,
                    content: $0.content,
                    toolTraces: [],
                    createdCommitments: [],
                    conflicts: [],
                    timestamp: $0.createdAt
                )
            }
        } catch {
            // Keep local chat state
        }
    }

    func sendChatMessage(_ text: String) async {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, !isSendingChat else { return }

        messages.append(
            LocalChatBubble(
                id: UUID().uuidString,
                role: "user",
                content: trimmed,
                toolTraces: [],
                createdCommitments: [],
                conflicts: [],
                timestamp: Date()
            )
        )
        isSendingChat = true
        defer { isSendingChat = false }

        do {
            let resp = try await apiClient.sendChat(message: trimmed)
            messages.append(
                LocalChatBubble(
                    id: UUID().uuidString,
                    role: "assistant",
                    content: resp.reply,
                    toolTraces: resp.toolTraces,
                    createdCommitments: resp.createdCommitments,
                    conflicts: resp.conflictsDetected,
                    timestamp: Date()
                )
            )
            await refreshSchedule()
            await refreshPlaces()
        } catch {
            messages.append(
                LocalChatBubble(
                    id: UUID().uuidString,
                    role: "assistant",
                    content: "Couldn't reach STA backend: \(error.localizedDescription)",
                    toolTraces: [],
                    createdCommitments: [],
                    conflicts: [],
                    timestamp: Date()
                )
            )
        }
    }

    func completeCommitment(_ commitment: CommitmentDTO) async {
        do {
            _ = try await apiClient.markCommitmentStatus(id: commitment.id, status: "completed")
            await refreshSchedule()
        } catch {
            errorBanner = error.localizedDescription
        }
    }

    func createPlace(
        name: String,
        address: String?,
        latitude: Double,
        longitude: Double,
        radiusMeters: Double,
        wifiSsids: [String]
    ) async {
        do {
            let req = PlaceCreateRequest(
                name: name,
                aliases: [],
                address: address?.isEmpty == true ? nil : address,
                latitude: latitude,
                longitude: longitude,
                radiusMeters: radiusMeters,
                wifiSsids: wifiSsids
            )
            _ = try await apiClient.createPlace(req)
            await refreshPlaces()
        } catch {
            errorBanner = error.localizedDescription
        }
    }

    func createCommitment(
        title: String,
        timeMode: String,
        startAt: Date?,
        placeId: String?,
        rawLocation: String?,
        travelMode: String
    ) async {
        do {
            let endAt = startAt.map { $0.addingTimeInterval(3600) }
            let req = CommitmentCreateRequest(
                title: title,
                description: nil,
                timeMode: timeMode,
                startAt: timeMode == "fixed" ? startAt : nil,
                endAt: timeMode == "fixed" ? endAt : nil,
                placeId: placeId,
                rawLocation: rawLocation?.isEmpty == true ? nil : rawLocation,
                priority: 3,
                travelMode: travelMode,
                prepBufferMinutes: 10,
                sourceType: "manual"
            )
            _ = try await apiClient.createCommitment(req)
            await refreshSchedule()
        } catch {
            errorBanner = error.localizedDescription
        }
    }

    func syncProvider(_ provider: String) async {
        do {
            _ = try await apiClient.syncIntegration(provider: provider)
            await refreshSchedule()
            await refreshIntegrations()
        } catch {
            errorBanner = error.localizedDescription
        }
    }
}
