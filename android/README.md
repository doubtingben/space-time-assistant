# Space-Time Assistant — Android Client (Planned)

This directory will house the native **Kotlin + Jetpack Compose** Android client for Space-Time Assistant (STA).

## Shared Contract
- API specification: [`../shared/openapi.json`](../shared/openapi.json)
- Location ingestion endpoints:
  - `POST /v1/location/samples` (FusedLocationProviderClient + GeofencingClient + ActivityRecognitionClient)
  - `POST /v1/devices/register` (FCM push token registration)

## Planned Native Stack
- **Language / UI**: Kotlin, Jetpack Compose, Material 3
- **Active Location Tracking**: `FusedLocationProviderClient` (Foreground Service with persistent notification for reliable background tracking), `GeofencingClient` synced to backend `Place` definitions, `ActivityRecognitionClient`
- **Push & Alerts**: Firebase Cloud Messaging (FCM) + `NotificationManager` high-priority departure/arrival channels
- **Networking**: Ktor or Retrofit + Kotlinx Serialization generated against `shared/openapi.json`
