import CoreLocation
import MapKit
import SwiftUI

struct PlacesView: View {
    @Environment(AppState.self) private var appState
    @State private var cameraPosition: MapCameraPosition = .userLocation(fallback: .automatic)
    @State private var showingAddPlace = false

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                Map(position: $cameraPosition) {
                    UserAnnotation()
                    ForEach(appState.places) { place in
                        let coord = CLLocationCoordinate2D(latitude: place.latitude, longitude: place.longitude)
                        Marker(place.name, coordinate: coord)
                        MapCircle(center: coord, radius: place.radiusMeters)
                            .foregroundStyle(.blue.opacity(0.15))
                            .stroke(.blue, lineWidth: 1.5)
                    }
                }
                .frame(height: 260)

                List {
                    Section("Live Geophysical Tracking") {
                        LabeledContent("Permission", value: appState.locationTracker.authorizationLabel)
                        LabeledContent("Motion", value: appState.locationTracker.latestMotionState.capitalized)
                        LabeledContent("Active Geofences", value: "\(appState.locationTracker.monitoredRegionCount)")
                        LabeledContent("Offline Queue", value: "\(appState.locationTracker.queuedSampleCount) sample(s)")

                        if let place = appState.overview?.location?.currentPlace {
                            LabeledContent("Inferred Place", value: place.name)
                        } else if let coord = appState.locationTracker.latestCoordinate {
                            LabeledContent(
                                "GPS Fix",
                                value: String(format: "%.5f, %.5f", coord.latitude, coord.longitude)
                            )
                        }

                        HStack {
                            Button("Send Ping Now") {
                                Task { await appState.locationTracker.sendManualPing() }
                            }
                            .buttonStyle(.borderedProminent)
                            .controlSize(.small)

                            Spacer()

                            if !appState.locationTracker.hasAlwaysPermission {
                                Button("Upgrade to Always") {
                                    appState.locationTracker.requestPermissions()
                                }
                                .buttonStyle(.bordered)
                                .controlSize(.small)
                            }
                        }
                    }

                    Section("Designated Places (\(appState.places.count))") {
                        if appState.places.isEmpty {
                            Text("Add places like Home, Office, or Trader Joe's to enable geofence arrival alerts.")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        } else {
                            ForEach(appState.places) { place in
                                VStack(alignment: .leading, spacing: 3) {
                                    HStack {
                                        Text(place.name).font(.headline)
                                        Spacer()
                                        Text("\(Int(place.radiusMeters))m radius")
                                            .font(.caption)
                                            .foregroundStyle(.secondary)
                                    }
                                    if let addr = place.address, !addr.isEmpty {
                                        Text(addr).font(.caption).foregroundStyle(.secondary)
                                    }
                                    if !place.wifiSsids.isEmpty {
                                        Label(place.wifiSsids.joined(separator: ", "), systemImage: "wifi")
                                            .font(.caption2)
                                            .foregroundStyle(.secondary)
                                    }
                                }
                            }
                        }
                    }
                }
            }
            .navigationTitle("Places & Tracking")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        showingAddPlace = true
                    } label: {
                        Image(systemName: "plus")
                    }
                }
            }
            .sheet(isPresented: $showingAddPlace) {
                AddPlaceSheet()
            }
        }
    }
}

private struct AddPlaceSheet: View {
    @Environment(AppState.self) private var appState
    @Environment(\.dismiss) private var dismiss

    @State private var name = ""
    @State private var address = ""
    @State private var latitudeText = ""
    @State private var longitudeText = ""
    @State private var radiusMeters: Double = 100
    @State private var wifiSsid = ""

    var body: some View {
        NavigationStack {
            Form {
                Section("Place Details") {
                    TextField("Name (e.g. Home, Trader Joe's)", text: $name)
                    TextField("Address (optional)", text: $address)
                    TextField("Wi-Fi SSID hint (optional)", text: $wifiSsid)
                }

                Section("Coordinates & Geofence") {
                    if let coord = appState.locationTracker.latestCoordinate {
                        Button("Use Current GPS Location") {
                            latitudeText = String(format: "%.6f", coord.latitude)
                            longitudeText = String(format: "%.6f", coord.longitude)
                        }
                    }
                    TextField("Latitude", text: $latitudeText)
                        .keyboardType(.numbersAndPunctuation)
                    TextField("Longitude", text: $longitudeText)
                        .keyboardType(.numbersAndPunctuation)

                    VStack(alignment: .leading) {
                        Text("Geofence Radius: \(Int(radiusMeters)) m")
                        Slider(value: $radiusMeters, in: 50 ... 500, step: 25)
                    }
                }
            }
            .navigationTitle("Add Designated Place")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        guard let lat = Double(latitudeText), let lon = Double(longitudeText) else { return }
                        let ssids = wifiSsid.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                            ? []
                            : [wifiSsid.trimmingCharacters(in: .whitespacesAndNewlines)]
                        Task {
                            await appState.createPlace(
                                name: name,
                                address: address,
                                latitude: lat,
                                longitude: lon,
                                radiusMeters: radiusMeters,
                                wifiSsids: ssids
                            )
                            dismiss()
                        }
                    }
                    .disabled(name.isEmpty || Double(latitudeText) == nil || Double(longitudeText) == nil)
                }
            }
            .onAppear {
                if let coord = appState.locationTracker.latestCoordinate {
                    latitudeText = String(format: "%.6f", coord.latitude)
                    longitudeText = String(format: "%.6f", coord.longitude)
                }
            }
        }
    }
}
