import Foundation

// MARK: - Date Decoding Helper

enum STAJSON {
    static func makeDecoder() -> JSONDecoder {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .custom { dec in
            let container = try dec.singleValueContainer()
            let str = try container.decode(String.self)
            let withFractional = ISO8601DateFormatter()
            withFractional.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
            if let date = withFractional.date(from: str) {
                return date
            }
            let standard = ISO8601DateFormatter()
            standard.formatOptions = [.withInternetDateTime]
            if let date = standard.date(from: str) {
                return date
            }
            throw DecodingError.dataCorruptedError(
                in: container,
                debugDescription: "Invalid ISO8601 date string: \(str)"
            )
        }
        return decoder
    }

    static func makeEncoder() -> JSONEncoder {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        return encoder
    }
}

// MARK: - Domain DTOs

struct PlaceDTO: Codable, Identifiable, Hashable, Sendable {
    let id: String
    let name: String
    let aliases: [String]
    let address: String?
    let latitude: Double
    let longitude: Double
    let radiusMeters: Double
    let wifiSsids: [String]
    let category: String?
    let notes: String?
    let createdAt: Date
    let updatedAt: Date

    enum CodingKeys: String, CodingKey {
        case id, name, aliases, address, latitude, longitude, category, notes
        case radiusMeters = "radius_meters"
        case wifiSsids = "wifi_ssids"
        case createdAt = "created_at"
        case updatedAt = "updated_at"
    }
}

struct PlaceCreateRequest: Codable, Sendable {
    let name: String
    let aliases: [String]
    let address: String?
    let latitude: Double
    let longitude: Double
    let radiusMeters: Double
    let wifiSsids: [String]

    enum CodingKeys: String, CodingKey {
        case name, aliases, address, latitude, longitude
        case radiusMeters = "radius_meters"
        case wifiSsids = "wifi_ssids"
    }
}

struct CommitmentDTO: Codable, Identifiable, Hashable, Sendable {
    let id: String
    let title: String
    let description: String?
    let timeMode: String
    let startAt: Date?
    let endAt: Date?
    let dueAt: Date?
    let placeId: String?
    let place: PlaceDTO?
    let rawLocation: String?
    let latitude: Double?
    let longitude: Double?
    let isVirtual: Bool
    let priority: Int
    let flexibility: String
    let prepBufferMinutes: Int
    let travelMode: String
    let sourceType: String
    let sourceId: String?
    let status: String
    let createdAt: Date
    let updatedAt: Date

    enum CodingKeys: String, CodingKey {
        case id, title, description, place, latitude, longitude, priority, flexibility, status
        case timeMode = "time_mode"
        case startAt = "start_at"
        case endAt = "end_at"
        case dueAt = "due_at"
        case placeId = "place_id"
        case rawLocation = "raw_location"
        case isVirtual = "is_virtual"
        case prepBufferMinutes = "prep_buffer_minutes"
        case travelMode = "travel_mode"
        case sourceType = "source_type"
        case sourceId = "source_id"
        case createdAt = "created_at"
        case updatedAt = "updated_at"
    }

    var locationLabel: String {
        if isVirtual { return "Virtual" }
        if let placeName = place?.name { return placeName }
        if let raw = rawLocation, !raw.isEmpty { return raw }
        return "No location"
    }
}

struct CommitmentCreateRequest: Codable, Sendable {
    let title: String
    let description: String?
    let timeMode: String
    let startAt: Date?
    let endAt: Date?
    let placeId: String?
    let rawLocation: String?
    let priority: Int
    let travelMode: String
    let prepBufferMinutes: Int
    let sourceType: String

    enum CodingKeys: String, CodingKey {
        case title, description, priority
        case timeMode = "time_mode"
        case startAt = "start_at"
        case endAt = "end_at"
        case placeId = "place_id"
        case rawLocation = "raw_location"
        case travelMode = "travel_mode"
        case prepBufferMinutes = "prep_buffer_minutes"
        case sourceType = "source_type"
    }
}

struct UserLocationStateDTO: Codable, Hashable, Sendable {
    let latitude: Double
    let longitude: Double
    let accuracyMeters: Double
    let motionState: String
    let speedMps: Double?
    let headingDeg: Double?
    let currentPlaceId: String?
    let currentPlace: PlaceDTO?
    let currentPlaceEnteredAt: Date?
    let primarySource: String
    let updatedAt: Date

    enum CodingKeys: String, CodingKey {
        case latitude, longitude
        case accuracyMeters = "accuracy_meters"
        case motionState = "motion_state"
        case speedMps = "speed_mps"
        case headingDeg = "heading_deg"
        case currentPlaceId = "current_place_id"
        case currentPlace = "current_place"
        case currentPlaceEnteredAt = "current_place_entered_at"
        case primarySource = "primary_source"
        case updatedAt = "updated_at"
    }
}

struct DeparturePlanDTO: Codable, Identifiable, Hashable, Sendable {
    var id: String { commitment.id }

    let commitment: CommitmentDTO
    let destinationName: String
    let destinationLat: Double
    let destinationLon: Double
    let distanceMeters: Double
    let travelSeconds: Int
    let prepBufferMinutes: Int
    let leaveBy: Date
    let minutesUntilLeave: Int
    let urgency: String
    let routingProvider: String
    let trafficAware: Bool

    enum CodingKeys: String, CodingKey {
        case commitment, urgency
        case destinationName = "destination_name"
        case destinationLat = "destination_lat"
        case destinationLon = "destination_lon"
        case distanceMeters = "distance_meters"
        case travelSeconds = "travel_seconds"
        case prepBufferMinutes = "prep_buffer_minutes"
        case leaveBy = "leave_by"
        case minutesUntilLeave = "minutes_until_leave"
        case routingProvider = "routing_provider"
        case trafficAware = "traffic_aware"
    }

    var travelMinutes: Int {
        max(1, Int((Double(travelSeconds) / 60.0).rounded()))
    }

    var countdownSummary: String {
        switch urgency {
        case "at_destination":
            return "You're already here"
        case "running_late":
            return "Running \(abs(minutesUntilLeave)) min late"
        case "leave_now":
            return minutesUntilLeave <= 0 ? "Leave now" : "Leave in \(minutesUntilLeave) min"
        default:
            if minutesUntilLeave >= 60 {
                let hrs = minutesUntilLeave / 60
                let mins = minutesUntilLeave % 60
                return "Leave in \(hrs)h \(mins)m"
            }
            return "Leave in \(minutesUntilLeave) min"
        }
    }
}

struct ConflictItemDTO: Codable, Identifiable, Hashable, Sendable {
    var id: String { "\(firstCommitment.id)-\(secondCommitment.id)-\(conflictType)" }

    let conflictType: String
    let severity: String
    let firstCommitment: CommitmentDTO
    let secondCommitment: CommitmentDTO
    let availableGapMinutes: Int
    let requiredTravelMinutes: Int
    let shortfallMinutes: Int
    let summary: String

    enum CodingKeys: String, CodingKey {
        case severity, summary
        case conflictType = "conflict_type"
        case firstCommitment = "first_commitment"
        case secondCommitment = "second_commitment"
        case availableGapMinutes = "available_gap_minutes"
        case requiredTravelMinutes = "required_travel_minutes"
        case shortfallMinutes = "shortfall_minutes"
    }
}

struct ScheduleOverviewDTO: Codable, Sendable {
    let generatedAt: Date
    let location: UserLocationStateDTO?
    let nextDeparture: DeparturePlanDTO?
    let departurePlans: [DeparturePlanDTO]
    let upcomingCommitments: [CommitmentDTO]
    let spaceOnlyCommitments: [CommitmentDTO]
    let currentPlaceCommitments: [CommitmentDTO]
    let conflicts: [ConflictItemDTO]

    enum CodingKeys: String, CodingKey {
        case location, conflicts
        case generatedAt = "generated_at"
        case nextDeparture = "next_departure"
        case departurePlans = "departure_plans"
        case upcomingCommitments = "upcoming_commitments"
        case spaceOnlyCommitments = "space_only_commitments"
        case currentPlaceCommitments = "current_place_commitments"
    }
}

struct AlertDTO: Codable, Identifiable, Hashable, Sendable {
    let id: String
    let alertType: String
    let commitmentId: String?
    let placeId: String?
    let urgency: String
    let title: String
    let body: String
    let delivered: Bool
    let createdAt: Date

    enum CodingKeys: String, CodingKey {
        case id, urgency, title, body, delivered
        case alertType = "alert_type"
        case commitmentId = "commitment_id"
        case placeId = "place_id"
        case createdAt = "created_at"
    }
}

struct LocationSamplePayload: Codable, Sendable {
    let source: String
    let deviceId: String
    let latitude: Double
    let longitude: Double
    let accuracyMeters: Double
    let altitudeMeters: Double?
    let speedMps: Double?
    let headingDeg: Double?
    let motionState: String
    let batteryLevel: Double?
    let eventType: String?
    let placeHintId: String?
    let recordedAt: Date

    enum CodingKeys: String, CodingKey {
        case source, latitude, longitude
        case deviceId = "device_id"
        case accuracyMeters = "accuracy_meters"
        case altitudeMeters = "altitude_meters"
        case speedMps = "speed_mps"
        case headingDeg = "heading_deg"
        case motionState = "motion_state"
        case batteryLevel = "battery_level"
        case eventType = "event_type"
        case placeHintId = "place_hint_id"
        case recordedAt = "recorded_at"
    }
}

struct LocationBatchRequest: Codable, Sendable {
    let samples: [LocationSamplePayload]
}

struct LocationIngestResultDTO: Codable, Sendable {
    let ingestedCount: Int
    let state: UserLocationStateDTO
    let arrivedPlace: PlaceDTO?
    let departedPlace: PlaceDTO?
    let triggeredAlerts: [AlertDTO]

    enum CodingKeys: String, CodingKey {
        case state
        case ingestedCount = "ingested_count"
        case arrivedPlace = "arrived_place"
        case departedPlace = "departed_place"
        case triggeredAlerts = "triggered_alerts"
    }
}

struct ChatToolTraceDTO: Codable, Identifiable, Hashable, Sendable {
    var id: String { "\(tool)-\(resultSummary)" }
    let tool: String
    let resultSummary: String

    enum CodingKeys: String, CodingKey {
        case tool
        case resultSummary = "result_summary"
    }
}

struct ChatMessageDTO: Codable, Identifiable, Hashable, Sendable {
    let id: String
    let sessionId: String
    let role: String
    let content: String
    let createdAt: Date

    enum CodingKeys: String, CodingKey {
        case id, role, content
        case sessionId = "session_id"
        case createdAt = "created_at"
    }
}

struct ChatResponseDTO: Codable, Sendable {
    let sessionId: String
    let reply: String
    let toolTraces: [ChatToolTraceDTO]
    let createdCommitments: [CommitmentDTO]
    let conflictsDetected: [ConflictItemDTO]

    enum CodingKeys: String, CodingKey {
        case reply
        case sessionId = "session_id"
        case toolTraces = "tool_traces"
        case createdCommitments = "created_commitments"
        case conflictsDetected = "conflicts_detected"
    }
}

struct IntegrationStatusDTO: Codable, Identifiable, Hashable, Sendable {
    var id: String { provider }
    let provider: String
    let connected: Bool
    let configured: Bool
    let expiresAt: Date?
    let lastSyncCursorPresent: Bool
    let authUrl: String?

    enum CodingKeys: String, CodingKey {
        case provider, connected, configured
        case expiresAt = "expires_at"
        case lastSyncCursorPresent = "last_sync_cursor_present"
        case authUrl = "auth_url"
    }

    var displayName: String {
        switch provider {
        case "google_calendar": return "Google Calendar"
        case "ticktick": return "TickTick"
        default: return provider.capitalized
        }
    }
}

struct SyncRunResultDTO: Codable, Sendable {
    let provider: String
    let syncedCount: Int
    let createdCount: Int
    let updatedCount: Int
    let errors: [String]

    enum CodingKeys: String, CodingKey {
        case provider, errors
        case syncedCount = "synced_count"
        case createdCount = "created_count"
        case updatedCount = "updated_count"
    }
}
