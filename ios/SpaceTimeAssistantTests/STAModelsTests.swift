import XCTest
@testable import SpaceTimeAssistant

final class STAModelsTests: XCTestCase {
    func testScheduleOverviewDecodingAndDepartureCountdown() throws {
        let json = """
        {
          "generated_at": "2026-12-15T14:00:00Z",
          "location": {
            "latitude": 40.7420,
            "longitude": -73.9920,
            "accuracy_meters": 12.5,
            "motion_state": "stationary",
            "speed_mps": 0.0,
            "heading_deg": null,
            "current_place_id": "place-1",
            "current_place": {
              "id": "place-1",
              "name": "Home",
              "aliases": ["house"],
              "address": "123 Main St",
              "latitude": 40.7420,
              "longitude": -73.9920,
              "radius_meters": 100.0,
              "wifi_ssids": ["HomeWiFi"],
              "category": null,
              "notes": null,
              "created_at": "2026-12-14T10:00:00Z",
              "updated_at": "2026-12-14T10:00:00Z"
            },
            "current_place_entered_at": "2026-12-15T12:00:00Z",
            "primary_source": "ios_gps",
            "updated_at": "2026-12-15T14:00:00Z"
          },
          "next_departure": {
            "commitment": {
              "id": "c-1",
              "title": "Dentist Appointment",
              "description": null,
              "time_mode": "fixed",
              "start_at": "2026-12-15T15:00:00Z",
              "end_at": "2026-12-15T16:00:00Z",
              "due_at": null,
              "place_id": null,
              "place": null,
              "raw_location": "Midtown Dental",
              "latitude": 40.7580,
              "longitude": -73.9855,
              "is_virtual": false,
              "priority": 4,
              "flexibility": "rigid",
              "prep_buffer_minutes": 10,
              "travel_mode": "driving",
              "source_type": "google_calendar",
              "source_id": "evt-1",
              "status": "pending",
              "created_at": "2026-12-14T10:00:00Z",
              "updated_at": "2026-12-14T10:00:00Z"
            },
            "destination_name": "Midtown Dental",
            "destination_lat": 40.7580,
            "destination_lon": -73.9855,
            "distance_meters": 2500.0,
            "travel_seconds": 900,
            "prep_buffer_minutes": 10,
            "leave_by": "2026-12-15T14:35:00Z",
            "minutes_until_leave": 35,
            "urgency": "on_track",
            "routing_provider": "heuristic",
            "traffic_aware": false
          },
          "departure_plans": [],
          "upcoming_commitments": [],
          "space_only_commitments": [],
          "current_place_commitments": [],
          "conflicts": []
        }
        """

        let decoder = STAJSON.makeDecoder()
        let overview = try decoder.decode(ScheduleOverviewDTO.self, from: Data(json.utf8))

        XCTAssertEqual(overview.location?.currentPlace?.name, "Home")
        XCTAssertEqual(overview.nextDeparture?.destinationName, "Midtown Dental")
        XCTAssertEqual(overview.nextDeparture?.travelMinutes, 15)
        XCTAssertEqual(overview.nextDeparture?.countdownSummary, "Leave in 35 min")
    }
}
