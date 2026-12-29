import SwiftUI
import UIKit
import UserNotifications

final class STAAppDelegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    weak var appState: AppState?

    func application(
        _ application: UIApplication,
        didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil
    ) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        return true
    }

    func application(
        _ application: UIApplication,
        didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data
    ) {
        Task { @MainActor [weak self] in
            await self?.appState?.notificationService.handleAPNsDeviceToken(deviceToken)
        }
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        willPresent notification: UNNotification
    ) async -> UNNotificationPresentationOptions {
        [.banner, .sound, .list]
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        didReceive response: UNNotificationResponse
    ) async {
        if response.actionIdentifier == "STA_ASK_AGENT" {
            Task { @MainActor [weak self] in
                self?.appState?.selectedTab = .chat
                await self?.appState?.sendChatMessage("I'm running behind — help me reschedule or adjust my next commitment.")
            }
        }
    }
}

@main
struct SpaceTimeAssistantApp: App {
    @UIApplicationDelegateAdaptor(STAAppDelegate.self) private var appDelegate
    @State private var appState = AppState()

    var body: some Scene {
        WindowGroup {
            RootTabView()
                .environment(appState)
                .task {
                    appDelegate.appState = appState
                    await appState.refreshAll()
                }
                .onOpenURL { url in
                    guard url.scheme?.lowercased() == "sta" else { return }
                    switch url.host?.lowercased() {
                    case "oauth-complete":
                        Task { await appState.refreshAll() }
                    case "configure", "pair":
                        Task { await appState.applyPairingURL(url) }
                    default:
                        break
                    }
                }
        }
    }
}
