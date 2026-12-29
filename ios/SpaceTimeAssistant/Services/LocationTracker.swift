import CoreLocation
import CoreMotion
import Foundation
import MapKit
import Observation
import UIKit

/// Active multi-source geophysical tracker combining:
/// 1. CoreLocation continuous + significant location changes (background-capable)
/// 2. CoreLocation Visits (arrivals & departures)
/// 3. CoreLocation Circular Region Geofences synced from STA designated Places
/// 4. CoreMotion Activity Recognition (stationary, walking, running, automotive, cycling)
/// 5. Offline queue with automatic batch flush to STA backend
@MainActor
@Observable
final class LocationTracker: NSObject {
    private let locationManager = CLLocationManager()
    private let motionManager = CMMotionActivityManager()

    var authorizationStatus: CLAuthorizationStatus = .notDetermined
    var isTracking: Bool = false
    var latestCoordinate: CLLocationCoordinate2D?
    var latestAccuracyMeters: Double?
    var latestMotionState: String = "unknown"
    var monitoredRegionCount: Int = 0
    var queuedSampleCount: Int = 0
    var lastSyncDate: Date?
    var lastErrorMessage: String?

    private var pendingSamples: [LocationSamplePayload] = []
    private var lastUploadAt: Date = .distantPast
    private let deviceId: String = UIDevice.current.identifierForVendor?.uuidString ?? "ios-device"

    var onIngestResult: ((LocationIngestResultDTO) -> Void)?
    private var apiClient: STAApiClient?

    override init() {
        super.init()
        locationManager.delegate = self
        locationManager.desiredAccuracy = kCLLocationAccuracyBest
        locationManager.distanceFilter = 25 // meters
        locationManager.activityType = .otherNavigation
        locationManager.pausesLocationUpdatesAutomatically = false
        authorizationStatus = locationManager.authorizationStatus
    }

    func configure(apiClient: STAApiClient) {
        self.apiClient = apiClient
    }

    var hasAlwaysPermission: Bool {
        authorizationStatus == .authorizedAlways
    }

    var authorizationLabel: String {
        switch authorizationStatus {
        case .authorizedAlways: return "Always (Active)"
        case .authorizedWhenInUse: return "When In Use (Upgrade to Always)"
        case .denied: return "Denied"
        case .restricted: return "Restricted"
        case .notDetermined: return "Not Requested"
        @unknown default: return "Unknown"
        }
    }

    func requestPermissions() {
        switch locationManager.authorizationStatus {
        case .notDetermined:
            locationManager.requestWhenInUseAuthorization()
        case .authorizedWhenInUse:
            locationManager.requestAlwaysAuthorization()
        case .authorizedAlways:
            startTracking()
        case .denied, .restricted:
            openSystemSettings()
        @unknown default:
            break
        }
    }

    func openSystemSettings() {
        guard let url = URL(string: UIApplication.openSettingsURLString) else { return }
        UIApplication.shared.open(url)
    }

    private var hasLocationBackgroundMode: Bool {
        let modes = Bundle.main.object(forInfoDictionaryKey: "UIBackgroundModes") as? [String] ?? []
        return modes.contains("location")
    }

    func startTracking() {
        guard authorizationStatus == .authorizedAlways || authorizationStatus == .authorizedWhenInUse else {
            return
        }
        if authorizationStatus == .authorizedAlways, hasLocationBackgroundMode {
            locationManager.allowsBackgroundLocationUpdates = true
            locationManager.showsBackgroundLocationIndicator = true
        }
        locationManager.startUpdatingLocation()
        locationManager.startMonitoringSignificantLocationChanges()
        locationManager.startMonitoringVisits()
        startMotionUpdates()
        isTracking = true
    }

    func stopTracking() {
        locationManager.stopUpdatingLocation()
        locationManager.stopMonitoringSignificantLocationChanges()
        locationManager.stopMonitoringVisits()
        motionManager.stopActivityUpdates()
        isTracking = false
    }

    /// Synchronize iOS hardware geofences (max 20) with the user's designated Places.
    func syncGeofences(for places: [PlaceDTO]) {
        guard CLLocationManager.isMonitoringAvailable(for: CLCircularRegion.self) else { return }
        for region in locationManager.monitoredRegions {
            locationManager.stopMonitoring(for: region)
        }
        for place in places.prefix(20) {
            let radius = min(max(place.radiusMeters, 50.0), locationManager.maximumRegionMonitoringDistance)
            let region = CLCircularRegion(
                center: CLLocationCoordinate2D(latitude: place.latitude, longitude: place.longitude),
                radius: radius,
                identifier: place.id
            )
            region.notifyOnEntry = true
            region.notifyOnExit = true
            locationManager.startMonitoring(for: region)
        }
        monitoredRegionCount = locationManager.monitoredRegions.count
    }

    /// Force an immediate location sample upload using the latest known coordinate.
    func sendManualPing() async {
        locationManager.requestLocation()
        if let coord = latestCoordinate {
            enqueueSample(
                source: "ios_gps",
                coordinate: coord,
                accuracy: latestAccuracyMeters ?? 20.0,
                altitude: nil,
                speed: nil,
                heading: nil,
                eventType: "manual_ping",
                placeHintId: nil,
                timestamp: Date()
            )
            await flushQueue(force: true)
        }
    }

    /// Compute an on-device Apple MapKit ETA hint for a destination.
    func estimateLocalMapKitETA(
        to destination: CLLocationCoordinate2D,
        travelMode: String
    ) async -> TimeInterval? {
        guard let origin = latestCoordinate else { return nil }
        let request = MKDirections.Request()
        request.source = MKMapItem(placemark: MKPlacemark(coordinate: origin))
        request.destination = MKMapItem(placemark: MKPlacemark(coordinate: destination))
        switch travelMode {
        case "walking": request.transportType = .walking
        case "transit": request.transportType = .transit
        default: request.transportType = .automobile
        }
        do {
            let directions = MKDirections(request: request)
            let response = try await directions.calculateETA()
            return response.expectedTravelTime
        } catch {
            return nil
        }
    }

    private func startMotionUpdates() {
        guard CMMotionActivityManager.isActivityAvailable() else { return }
        // Deliver callbacks on the main queue so the @MainActor-isolated closure
        // never trips Swift 6's runtime executor assertion on a background queue.
        motionManager.stopActivityUpdates()
        motionManager.startActivityUpdates(to: .main) { [weak self] activity in
            guard let activity else { return }
            let state: String
            if activity.automotive {
                state = "automotive"
            } else if activity.cycling {
                state = "cycling"
            } else if activity.running {
                state = "running"
            } else if activity.walking {
                state = "walking"
            } else if activity.stationary {
                state = "stationary"
            } else {
                state = "unknown"
            }
            self?.latestMotionState = state
        }
    }

    func enqueueSample(
        source: String,
        coordinate: CLLocationCoordinate2D,
        accuracy: Double,
        altitude: Double?,
        speed: Double?,
        heading: Double?,
        eventType: String?,
        placeHintId: String?,
        timestamp: Date
    ) {
        UIDevice.current.isBatteryMonitoringEnabled = true
        let rawBattery = UIDevice.current.batteryLevel
        let battery: Double? = rawBattery >= 0 ? Double(rawBattery) : nil

        let payload = LocationSamplePayload(
            source: source,
            deviceId: deviceId,
            latitude: coordinate.latitude,
            longitude: coordinate.longitude,
            accuracyMeters: max(0.0, accuracy),
            altitudeMeters: altitude,
            speedMps: (speed ?? -1) >= 0 ? speed : nil,
            headingDeg: (heading ?? -1) >= 0 ? heading : nil,
            motionState: latestMotionState,
            batteryLevel: battery,
            eventType: eventType,
            placeHintId: placeHintId,
            recordedAt: timestamp
        )
        pendingSamples.append(payload)
        if pendingSamples.count > 200 {
            pendingSamples.removeFirst(pendingSamples.count - 200)
        }
        queuedSampleCount = pendingSamples.count
    }

    func flushQueue(force: Bool = false) async {
        guard let apiClient, !pendingSamples.isEmpty else { return }
        if !force, Date().timeIntervalSince(lastUploadAt) < 15 {
            return
        }
        let batch = pendingSamples
        do {
            let result = try await apiClient.uploadLocationBatch(batch)
            pendingSamples.removeFirst(min(batch.count, pendingSamples.count))
            queuedSampleCount = pendingSamples.count
            lastUploadAt = Date()
            lastSyncDate = lastUploadAt
            lastErrorMessage = nil
            onIngestResult?(result)
        } catch {
            lastErrorMessage = error.localizedDescription
        }
    }
}

// MARK: - CLLocationManagerDelegate

extension LocationTracker: CLLocationManagerDelegate {
    nonisolated func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        let status = manager.authorizationStatus
        Task { @MainActor [weak self] in
            guard let self else { return }
            self.authorizationStatus = status
            if status == .authorizedAlways || status == .authorizedWhenInUse {
                self.startTracking()
            } else if status == .denied || status == .restricted {
                self.stopTracking()
            }
        }
    }

    nonisolated func locationManager(
        _ manager: CLLocationManager,
        didUpdateLocations locations: [CLLocation]
    ) {
        guard let latest = locations.last else { return }
        let coord = latest.coordinate
        let acc = latest.horizontalAccuracy
        let alt = latest.altitude
        let spd = latest.speed
        let crs = latest.course
        let ts = latest.timestamp

        Task { @MainActor [weak self] in
            guard let self else { return }
            self.latestCoordinate = coord
            self.latestAccuracyMeters = acc
            self.enqueueSample(
                source: "ios_gps",
                coordinate: coord,
                accuracy: acc,
                altitude: alt,
                speed: spd,
                heading: crs,
                eventType: nil,
                placeHintId: nil,
                timestamp: ts
            )
            await self.flushQueue(force: false)
        }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didEnterRegion region: CLRegion) {
        guard let circular = region as? CLCircularRegion else { return }
        let center = circular.center
        let regionId = circular.identifier
        Task { @MainActor [weak self] in
            guard let self else { return }
            self.enqueueSample(
                source: "ios_geofence",
                coordinate: center,
                accuracy: 15.0,
                altitude: nil,
                speed: nil,
                heading: nil,
                eventType: "geofence_enter",
                placeHintId: regionId,
                timestamp: Date()
            )
            await self.flushQueue(force: true)
        }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didExitRegion region: CLRegion) {
        guard let circular = region as? CLCircularRegion else { return }
        let center = circular.center
        let regionId = circular.identifier
        Task { @MainActor [weak self] in
            guard let self else { return }
            self.enqueueSample(
                source: "ios_geofence",
                coordinate: center,
                accuracy: 25.0,
                altitude: nil,
                speed: nil,
                heading: nil,
                eventType: "geofence_exit",
                placeHintId: regionId,
                timestamp: Date()
            )
            await self.flushQueue(force: true)
        }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didVisit visit: CLVisit) {
        let coord = visit.coordinate
        let acc = visit.horizontalAccuracy
        let isDeparture = visit.departureDate != Date.distantFuture
        let eventType = isDeparture ? "visit_departure" : "visit_arrival"
        let ts = isDeparture ? visit.departureDate : visit.arrivalDate

        Task { @MainActor [weak self] in
            guard let self else { return }
            self.enqueueSample(
                source: "ios_visit",
                coordinate: coord,
                accuracy: acc,
                altitude: nil,
                speed: nil,
                heading: nil,
                eventType: eventType,
                placeHintId: nil,
                timestamp: ts
            )
            await self.flushQueue(force: true)
        }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
        let msg = error.localizedDescription
        Task { @MainActor [weak self] in
            self?.lastErrorMessage = msg
        }
    }
}
