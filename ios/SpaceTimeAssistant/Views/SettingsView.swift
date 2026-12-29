import AuthenticationServices
import SwiftUI
import VisionKit

struct SettingsView: View {
    private enum Field {
        case url
        case token
    }

    @Environment(AppState.self) private var appState
    @Environment(\.webAuthenticationSession) private var webAuthSession

    @FocusState private var focusedField: Field?
    @State private var urlDraft = ""
    @State private var tokenDraft = ""
    @State private var statusMessage: String?
    @State private var showingQRScanner = false

    var body: some View {
        NavigationStack {
            Form {
                Section("Backend Tunnel (cloudflared)") {
                    TextField("https://sta.yourdomain.com", text: $urlDraft)
                        .focused($focusedField, equals: .url)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .keyboardType(.URL)
                        .submitLabel(.next)
                        .onSubmit { focusedField = .token }
                    SecureField("STA API Bearer Token", text: $tokenDraft)
                        .focused($focusedField, equals: .token)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .submitLabel(.done)
                        .onSubmit { focusedField = nil }

                    HStack {
                        Button("Save & Test Connection") {
                            focusedField = nil
                            Task {
                                await appState.saveConnectionSettings(url: urlDraft, token: tokenDraft)
                                statusMessage = appState.isConnected
                                    ? "Connected to STA backend."
                                    : (appState.errorBanner ?? "Connection failed.")
                            }
                        }
                        .buttonStyle(.borderedProminent)

                        Spacer()

                        Label(
                            appState.isConnected ? "Online" : "Offline",
                            systemImage: appState.isConnected ? "checkmark.circle.fill" : "xmark.circle.fill"
                        )
                        .font(.caption.bold())
                        .foregroundStyle(appState.isConnected ? .green : .red)
                    }

                    Button {
                        focusedField = nil
                        showingQRScanner = true
                    } label: {
                        Label("Scan Pairing QR Code", systemImage: "qrcode.viewfinder")
                    }

                    if let statusMessage {
                        Text(statusMessage)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }

                Section("Event Sources") {
                    if appState.integrations.isEmpty {
                        Text("Connect to your STA backend to configure Google Calendar and TickTick.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    } else {
                        ForEach(appState.integrations) { source in
                            HStack {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(source.displayName).font(.headline)
                                    Text(
                                        source.connected
                                            ? "Connected"
                                            : (source.configured ? "Ready to connect" : "Add OAuth keys in .env")
                                    )
                                    .font(.caption)
                                    .foregroundStyle(source.connected ? .green : .secondary)
                                }
                                Spacer()
                                if source.connected {
                                    Button("Sync") {
                                        Task { await appState.syncProvider(source.provider) }
                                    }
                                    .buttonStyle(.bordered)
                                    .controlSize(.small)
                                } else if let authStr = source.authUrl, let url = URL(string: authStr) {
                                    Button("Connect") {
                                        Task {
                                            _ = try? await webAuthSession.authenticate(
                                                using: url,
                                                callbackURLScheme: "sta"
                                            )
                                            await appState.refreshAll()
                                        }
                                    }
                                    .buttonStyle(.borderedProminent)
                                    .controlSize(.small)
                                }
                            }
                        }
                    }
                }

                Section("Permissions & Notifications") {
                    LabeledContent("Location", value: appState.locationTracker.authorizationLabel)
                    Button("Request Always Location") {
                        appState.locationTracker.requestPermissions()
                    }
                    if !appState.locationTracker.hasAlwaysPermission {
                        Button("Open iOS Settings") {
                            appState.locationTracker.openSystemSettings()
                        }
                    }
                    Button("Enable Notifications") {
                        Task { await appState.notificationService.requestAuthorization() }
                    }
                    Button("Send Local Test Notification") {
                        appState.notificationService.sendTestNotification()
                    }
                }
            }
            .navigationTitle("Settings")
            .scrollDismissesKeyboard(.interactively)
            .toolbar {
                ToolbarItemGroup(placement: .keyboard) {
                    Spacer()
                    Button("Done") {
                        focusedField = nil
                    }
                }
            }
            .onAppear {
                urlDraft = appState.backendURL
                tokenDraft = appState.apiToken
                if let msg = appState.pairingStatusMessage {
                    statusMessage = msg
                }
            }
            .onChange(of: appState.backendURL) { _, newValue in
                urlDraft = newValue
            }
            .onChange(of: appState.apiToken) { _, newValue in
                tokenDraft = newValue
            }
            .onChange(of: appState.pairingStatusMessage) { _, newValue in
                if let newValue {
                    statusMessage = newValue
                }
            }
            .sheet(isPresented: $showingQRScanner) {
                PairingQRScannerSheet { url in
                    Task {
                        _ = await appState.applyPairingURL(url)
                        statusMessage = appState.pairingStatusMessage
                    }
                }
            }
        }
    }
}

private struct PairingQRScannerSheet: View {
    @Environment(\.dismiss) private var dismiss
    let onScanned: (URL) -> Void

    var body: some View {
        NavigationStack {
            Group {
                if DataScannerViewController.isSupported && DataScannerViewController.isAvailable {
                    QRDataScannerRepresentable { payload in
                        if let url = URL(string: payload), url.scheme?.lowercased() == "sta" {
                            onScanned(url)
                            dismiss()
                        }
                    }
                    .ignoresSafeArea(edges: .bottom)
                } else {
                    ContentUnavailableView(
                        "Camera Scanner Unavailable",
                        systemImage: "qrcode.viewfinder",
                        description: Text("Point your iPhone Camera app at the QR code from scripts/pair-ios.py, or enter the URL and token manually.")
                    )
                }
            }
            .navigationTitle("Scan Pairing QR")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
            }
        }
    }
}

private struct QRDataScannerRepresentable: UIViewControllerRepresentable {
    let onCodeScanned: (String) -> Void

    func makeCoordinator() -> Coordinator {
        Coordinator(onCodeScanned: onCodeScanned)
    }

    func makeUIViewController(context: Context) -> DataScannerViewController {
        let scanner = DataScannerViewController(
            recognizedDataTypes: [.barcode(symbologies: [.qr])],
            qualityLevel: .balanced,
            recognizesMultipleItems: false,
            isHighFrameRateTrackingEnabled: false,
            isHighlightingEnabled: true
        )
        scanner.delegate = context.coordinator
        try? scanner.startScanning()
        return scanner
    }

    func updateUIViewController(_ uiViewController: DataScannerViewController, context: Context) {}

    static func dismantleUIViewController(_ uiViewController: DataScannerViewController, coordinator: Coordinator) {
        uiViewController.stopScanning()
    }

    @MainActor
    final class Coordinator: NSObject, DataScannerViewControllerDelegate {
        private let onCodeScanned: (String) -> Void
        private var didEmit = false

        init(onCodeScanned: @escaping (String) -> Void) {
            self.onCodeScanned = onCodeScanned
        }

        func dataScanner(
            _ dataScanner: DataScannerViewController,
            didAdd addedItems: [RecognizedItem],
            allItems: [RecognizedItem]
        ) {
            guard !didEmit else { return }
            for item in addedItems {
                if case let .barcode(barcode) = item, let payload = barcode.payloadStringValue {
                    didEmit = true
                    dataScanner.stopScanning()
                    onCodeScanned(payload)
                    return
                }
            }
        }
    }
}
