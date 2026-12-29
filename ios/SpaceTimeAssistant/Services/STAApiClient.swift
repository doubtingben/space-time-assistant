import Foundation

enum STAAPIError: LocalizedError {
    case invalidURL
    case httpError(statusCode: Int, message: String)

    var errorDescription: String? {
        switch self {
        case .invalidURL:
            return "Invalid STA backend URL. Check Settings."
        case let .httpError(code, msg):
            return "Server returned HTTP \(code): \(msg)"
        }
    }
}

/// Async URLSession client targeting the self-hosted STA backend over cloudflared HTTPS.
actor STAApiClient {
    private var baseURLString: String
    private var apiToken: String
    private let session: URLSession
    private let decoder = STAJSON.makeDecoder()
    private let encoder = STAJSON.makeEncoder()

    init(
        baseURLString: String = "http://localhost:8000",
        apiToken: String = "dev-local-token",
        session: URLSession = .shared
    ) {
        self.baseURLString = baseURLString
        self.apiToken = apiToken
        self.session = session
    }

    func updateCredentials(baseURL: String, token: String) {
        self.baseURLString = baseURL.trimmingCharacters(in: .whitespacesAndNewlines)
        self.apiToken = token.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private func makeRequest(
        path: String,
        method: String = "GET",
        body: Data? = nil,
        authenticated: Bool = true
    ) throws -> URLRequest {
        let trimmed = baseURLString.hasSuffix("/") ? String(baseURLString.dropLast()) : baseURLString
        guard let url = URL(string: trimmed + path) else {
            throw STAAPIError.invalidURL
        }
        var req = URLRequest(url: url)
        req.httpMethod = method
        req.timeoutInterval = 25
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        if authenticated, !apiToken.isEmpty {
            req.setValue("Bearer \(apiToken)", forHTTPHeaderField: "Authorization")
        }
        if let body {
            req.httpBody = body
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        return req
    }

    private func send<T: Decodable>(_ request: URLRequest) async throws -> T {
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw STAAPIError.httpError(statusCode: -1, message: "No HTTP response")
        }
        guard (200 ..< 300).contains(http.statusCode) else {
            let msg = String(data: data, encoding: .utf8) ?? "Unknown error"
            throw STAAPIError.httpError(statusCode: http.statusCode, message: msg)
        }
        return try decoder.decode(T.self, from: data)
    }

    func checkHealth() async throws -> Bool {
        let req = try makeRequest(path: "/health", authenticated: false)
        let (_, response) = try await session.data(for: req)
        return (response as? HTTPURLResponse)?.statusCode == 200
    }

    func fetchScheduleOverview(windowHours: Int = 72) async throws -> ScheduleOverviewDTO {
        let req = try makeRequest(path: "/v1/schedule/overview?window_hours=\(windowHours)")
        return try await send(req)
    }

    func fetchPlaces() async throws -> [PlaceDTO] {
        let req = try makeRequest(path: "/v1/places")
        return try await send(req)
    }

    func createPlace(_ payload: PlaceCreateRequest) async throws -> PlaceDTO {
        let body = try encoder.encode(payload)
        let req = try makeRequest(path: "/v1/places", method: "POST", body: body)
        return try await send(req)
    }

    func createCommitment(_ payload: CommitmentCreateRequest) async throws -> CommitmentDTO {
        let body = try encoder.encode(payload)
        let req = try makeRequest(path: "/v1/commitments", method: "POST", body: body)
        return try await send(req)
    }

    func markCommitmentStatus(id: String, status: String) async throws -> CommitmentDTO {
        let body = try JSONSerialization.data(withJSONObject: ["status": status])
        let req = try makeRequest(path: "/v1/commitments/\(id)", method: "PATCH", body: body)
        return try await send(req)
    }

    func uploadLocationBatch(_ samples: [LocationSamplePayload]) async throws -> LocationIngestResultDTO {
        let body = try encoder.encode(LocationBatchRequest(samples: samples))
        let req = try makeRequest(path: "/v1/location/samples", method: "POST", body: body)
        return try await send(req)
    }

    func sendChat(message: String, sessionId: String = "default") async throws -> ChatResponseDTO {
        let body = try JSONSerialization.data(withJSONObject: [
            "message": message,
            "session_id": sessionId,
        ])
        let req = try makeRequest(path: "/v1/chat", method: "POST", body: body)
        return try await send(req)
    }

    func fetchChatHistory(sessionId: String = "default") async throws -> [ChatMessageDTO] {
        let req = try makeRequest(path: "/v1/chat/history?session_id=\(sessionId)&limit=50")
        return try await send(req)
    }

    func fetchIntegrations() async throws -> [IntegrationStatusDTO] {
        let req = try makeRequest(path: "/v1/integrations/status")
        return try await send(req)
    }

    func syncIntegration(provider: String) async throws -> SyncRunResultDTO {
        let req = try makeRequest(path: "/v1/integrations/\(provider)/sync", method: "POST")
        return try await send(req)
    }

    func registerDevice(deviceId: String, pushToken: String, bundleId: String) async throws {
        let body = try JSONSerialization.data(withJSONObject: [
            "device_id": deviceId,
            "platform": "ios",
            "push_token": pushToken,
            "bundle_id": bundleId,
            "is_sandbox": true,
        ])
        let req = try makeRequest(path: "/v1/devices/register", method: "POST", body: body)
        let (_, response) = try await session.data(for: req)
        guard let http = response as? HTTPURLResponse, (200 ..< 300).contains(http.statusCode) else {
            throw STAAPIError.httpError(statusCode: 500, message: "Device registration failed")
        }
    }
}
