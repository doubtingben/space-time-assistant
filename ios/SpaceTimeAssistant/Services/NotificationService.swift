import Foundation
import Observation
import UIKit
import UserNotifications

/// Manages APNs registration, interactive notification categories, and local fallback alerts.
@MainActor
@Observable
final class NotificationService {
    var authorizationStatus: UNAuthorizationStatus = .notDetermined
    var apnsDeviceTokenHex: String?
    private var apiClient: STAApiClient?
    private let center = UNUserNotificationCenter.current()

    func configure(apiClient: STAApiClient) {
        self.apiClient = apiClient
        registerCategories()
        Task { await refreshStatus() }
    }

    var isAuthorized: Bool {
        authorizationStatus == .authorized || authorizationStatus == .provisional
    }

    func refreshStatus() async {
        let settings = await center.notificationSettings()
        authorizationStatus = settings.authorizationStatus
    }

    func requestAuthorization() async {
        do {
            let granted = try await center.requestAuthorization(
                options: [.alert, .sound, .badge, .timeSensitive]
            )
            await refreshStatus()
            if granted {
                UIApplication.shared.registerForRemoteNotifications()
            }
        } catch {
            // Ignored on simulator or restricted environments
        }
    }

    func handleAPNsDeviceToken(_ tokenData: Data) async {
        let hex = tokenData.map { String(format: "%02.2hhx", $0) }.joined()
        apnsDeviceTokenHex = hex
        guard let apiClient else { return }
        let deviceId = UIDevice.current.identifierForVendor?.uuidString ?? "ios-device"
        let bundleId = Bundle.main.bundleIdentifier ?? "com.spacetimeassistant.app"
        try? await apiClient.registerDevice(deviceId: deviceId, pushToken: hex, bundleId: bundleId)
    }

    /// Surface alerts returned directly from backend ingestion (instant local delivery).
    func surfaceBackendAlerts(_ alerts: [AlertDTO]) {
        for alert in alerts {
            let content = UNMutableNotificationContent()
            content.title = alert.title
            content.body = alert.body
            content.sound = .default
            content.categoryIdentifier = "STA_ALERT"
            if alert.urgency == "time_sensitive" {
                content.interruptionLevel = .timeSensitive
            }
            let trigger = UNTimeIntervalNotificationTrigger(timeInterval: 1, repeats: false)
            let req = UNNotificationRequest(
                identifier: "sta-alert-\(alert.id)",
                content: content,
                trigger: trigger
            )
            center.add(req)
        }
    }

    /// Schedule resilient local departure reminders for upcoming commitments.
    func syncLocalDepartureReminders(for plans: [DeparturePlanDTO]) {
        let pendingIds = plans.map { "sta-dep-\($0.commitment.id)" }
        center.removePendingNotificationRequests(withIdentifiers: pendingIds)

        let now = Date()
        for plan in plans.prefix(12) {
            guard plan.urgency != "at_destination" else { continue }
            let interval = plan.leaveBy.timeIntervalSince(now)
            guard interval > 30 else { continue }

            let content = UNMutableNotificationContent()
            content.title = "Time to move: \(plan.commitment.title)"
            content.body = "Leave now for \(plan.destinationName) (~\(plan.travelMinutes) min \(plan.commitment.travelMode))."
            content.sound = .default
            content.categoryIdentifier = "STA_ALERT"
            content.interruptionLevel = .timeSensitive

            let trigger = UNTimeIntervalNotificationTrigger(timeInterval: interval, repeats: false)
            let req = UNNotificationRequest(
                identifier: "sta-dep-\(plan.commitment.id)",
                content: content,
                trigger: trigger
            )
            center.add(req)
        }
    }

    func sendTestNotification() {
        let content = UNMutableNotificationContent()
        content.title = "STA Notification Test"
        content.body = "Departure & arrival alerts are working on this device."
        content.sound = .default
        content.categoryIdentifier = "STA_ALERT"
        let req = UNNotificationRequest(
            identifier: "sta-test-\(UUID().uuidString)",
            content: content,
            trigger: UNTimeIntervalNotificationTrigger(timeInterval: 2, repeats: false)
        )
        center.add(req)
    }

    private func registerCategories() {
        let leaving = UNNotificationAction(
            identifier: "STA_LEAVING",
            title: "I'm Leaving",
            options: []
        )
        let snooze = UNNotificationAction(
            identifier: "STA_SNOOZE_10M",
            title: "Snooze 10m",
            options: []
        )
        let askSTA = UNNotificationAction(
            identifier: "STA_ASK_AGENT",
            title: "Ask STA to Reschedule",
            options: [.foreground]
        )
        let category = UNNotificationCategory(
            identifier: "STA_ALERT",
            actions: [leaving, snooze, askSTA],
            intentIdentifiers: [],
            options: []
        )
        center.setNotificationCategories([category])
    }
}
