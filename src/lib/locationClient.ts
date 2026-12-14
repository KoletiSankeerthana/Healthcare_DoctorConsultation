export interface NetworkLocationMismatch {
  distance_km: number;
  suggested: PatientLocationState;
}

export interface PatientLocationState {
  latitude: number;
  longitude: number;
  address: string;
  street_address?: string;
  house_flat?: string;
  area?: string;
  locality: string;
  city: string;
  district: string;
  state: string;
  postal_code: string;
  country?: string;
  location_source: "GPS" | "MANUAL" | "REGISTERED_ADDRESS" | "NETWORK_IP" | string;
  save_to_profile?: boolean;
  is_temporary?: boolean;
  accuracy?: number | null;
  is_low_accuracy?: boolean;
  network_mismatch?: NetworkLocationMismatch | null;
  detected_at?: string | null;
  updated_at?: string | null;
  provider?: string;
}

export function getAuthHeaders(): Record<string, string> {
  if (typeof window === "undefined") return {};
  try {
    const tok = window.localStorage.getItem("mediverse_session_token");
    return tok ? { Authorization: `Bearer ${tok}` } : {};
  } catch {
    return {};
  }
}

export function getTempLocationStorageKey(userId?: string | null): string {
  return `mediverse_temp_search_location_${userId ? String(userId) : "guest"}`;
}

export interface GeocodeSuggestion {
  name: string;
  area: string;
  locality: string;
  city: string;
  district: string;
  state: string;
  postal_code: string;
  country?: string;
  lat: number;
  lng: number;
  latitude: number;
  longitude: number;
  formatted: string;
  formatted_address: string;
  provider?: string;
}

export interface GpsReading {
  latitude: number;
  longitude: number;
  accuracy: number | null;
  is_low_accuracy?: boolean;
  timestamp: string;
}

export interface NearbyHospitalItem {
  id: string;
  name: string;
  facility_type: string;
  address: string;
  locality?: string | null;
  city?: string | null;
  district?: string | null;
  state?: string | null;
  postal_code?: string | null;
  latitude: number;
  longitude: number;
  distance_km: number;
  phone?: string | null;
  website?: string | null;
  opening_hours?: string | null;
  verified_by_healvia: boolean;
  verification_status: string;
  provider_source: string;
  doctor_count?: number;
  doctor_ids?: string[];
  specialties?: string[];
  directions_url: string;
  google_maps_directions_url?: string;
}

export function detectBrowserGPS(): Promise<GpsReading> {
  return new Promise((resolve, reject) => {
    if (typeof window === "undefined" || !("geolocation" in navigator)) {
      reject(new Error("GPS_UNAVAILABLE: Geolocation is not supported by your browser. Please enter your location manually."));
      return;
    }

    const toReading = (pos: GeolocationPosition): GpsReading => {
      const acc =
        typeof pos.coords.accuracy === "number" && Number.isFinite(pos.coords.accuracy)
          ? Math.round(pos.coords.accuracy)
          : null;
      return {
        latitude: Number(pos.coords.latitude.toFixed(7)),
        longitude: Number(pos.coords.longitude.toFixed(7)),
        accuracy: acc,
        is_low_accuracy: acc != null && acc > 1000,
        timestamp: new Date(pos.timestamp || Date.now()).toISOString(),
      };
    };

    const mapError = (err: GeolocationPositionError): Error => {
      if (err.code === err.PERMISSION_DENIED) {
        return new Error("PERMISSION_DENIED: Location permission was denied. You can enter your address or town manually below.");
      }
      if (err.code === err.TIMEOUT) {
        return new Error("GPS_TIMEOUT: Detecting GPS coordinates timed out. Please retry or enter your location manually.");
      }
      return new Error("GPS_UNAVAILABLE: Live GPS signal is unavailable on this device. Please enter your location manually.");
    };

    // Prefer watchPosition with a brief refinement window so desktop/mobile devices do not
    // lock onto an inaccurate initial IP/cell-tower estimate before high-accuracy GPS/Wi-Fi arrives.
    if (typeof navigator.geolocation.watchPosition === "function") {
      let bestPos: GeolocationPosition | null = null;
      let watchId: number | null = null;
      let settled = false;
      let refineTimer: ReturnType<typeof setTimeout> | null = null;
      let maxTimer: ReturnType<typeof setTimeout> | null = null;

      const cleanup = () => {
        if (watchId != null && typeof navigator.geolocation.clearWatch === "function") {
          navigator.geolocation.clearWatch(watchId);
        }
        if (refineTimer) clearTimeout(refineTimer);
        if (maxTimer) clearTimeout(maxTimer);
      };

      const finishBest = () => {
        if (settled || !bestPos) return;
        settled = true;
        cleanup();
        resolve(toReading(bestPos));
      };

      maxTimer = setTimeout(() => {
        if (settled) return;
        if (bestPos) {
          finishBest();
        } else {
          settled = true;
          cleanup();
          reject(new Error("GPS_TIMEOUT: Detecting GPS coordinates timed out. Please retry or enter your location manually."));
        }
      }, 15000);

      watchId = navigator.geolocation.watchPosition(
        (pos) => {
          if (settled) return;
          const acc = typeof pos.coords.accuracy === "number" ? pos.coords.accuracy : Number.POSITIVE_INFINITY;
          const bestAcc = bestPos && typeof bestPos.coords.accuracy === "number" ? bestPos.coords.accuracy : Number.POSITIVE_INFINITY;
          if (!bestPos || acc < bestAcc) {
            bestPos = pos;
          }
          // High-accuracy lock achieved (<= 65m): return immediately
          if (acc <= 65) {
            finishBest();
            return;
          }
          // Start a short 3.5s refinement window after the first coarse fix to wait for a sharper fix
          if (!refineTimer) {
            refineTimer = setTimeout(finishBest, 3500);
          }
        },
        (err) => {
          if (settled) return;
          if (bestPos) {
            finishBest();
            return;
          }
          settled = true;
          cleanup();
          reject(mapError(err));
        },
        {
          enableHighAccuracy: true,
          timeout: 15000,
          maximumAge: 0,
        }
      );
      return;
    }

    navigator.geolocation.getCurrentPosition(
      (pos) => resolve(toReading(pos)),
      (err) => reject(mapError(err)),
      {
        enableHighAccuracy: true,
        timeout: 15000,
        maximumAge: 0
      }
    );
  });
}

export function haversineDistanceKm(lat1: number, lng1: number, lat2: number, lng2: number): number {
  const R = 6371.0;
  const toRad = (deg: number) => (deg * Math.PI) / 180;
  const dLat = toRad(lat2 - lat1);
  const dLng = toRad(lng2 - lng1);
  const a =
    Math.sin(dLat / 2) * Math.sin(dLat / 2) +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLng / 2) * Math.sin(dLng / 2);
  const c = 2 * Math.asin(Math.min(1, Math.sqrt(Math.max(0, a))));
  return Math.round(R * c * 10) / 10;
}

export async function fetchNetworkIpLocation(): Promise<PatientLocationState | null> {
  try {
    const controller = new AbortController();
    const t = setTimeout(() => controller.abort(), 4500);
    const res = await fetch("/api/location/ip", { cache: "no-store", signal: controller.signal });
    clearTimeout(t);
    if (!res.ok) return null;
    const data = await res.json().catch(() => null);
    if (!data || !data.success || data.latitude == null || data.longitude == null) return null;
    return {
      latitude: Number(data.latitude),
      longitude: Number(data.longitude),
      address: data.formatted_address || [data.locality, data.city, data.state, data.postal_code].filter(Boolean).join(", "),
      area: data.area || data.locality || data.city || "",
      locality: data.locality || data.city || "",
      city: data.city || data.locality || "",
      district: data.district || "",
      state: data.state || "",
      postal_code: data.postal_code || "",
      country: data.country || "India",
      location_source: "NETWORK_IP",
      provider: data.provider || "ipinfo",
      is_temporary: true
    };
  } catch {
    return null;
  }
}

/**
 * When a desktop/laptop browser returns Wi-Fi/network triangulation (accuracy > 80m)
 * instead of true hardware GPS, cross-check against live public IP location so
 * moved portable Wi-Fi hotspots (cached at an old neighborhood) are surfaced clearly.
 */
export async function crossCheckWithNetworkLocation(loc: PatientLocationState): Promise<PatientLocationState> {
  if (loc.accuracy != null && loc.accuracy <= 80) {
    return { ...loc, network_mismatch: null };
  }
  const ipLoc = await fetchNetworkIpLocation();
  if (!ipLoc) {
    return loc;
  }
  const distKm = haversineDistanceKm(loc.latitude, loc.longitude, ipLoc.latitude, ipLoc.longitude);
  if (distKm >= 8.0) {
    return {
      ...loc,
      network_mismatch: {
        distance_km: distKm,
        suggested: ipLoc
      }
    };
  }
  return { ...loc, network_mismatch: null };
}

export async function reverseGeocodeCoords(latitude: number, longitude: number): Promise<PatientLocationState> {
  const res = await fetch("/api/location/geocode", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode: "reverse", latitude, longitude }),
    cache: "no-store"
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok || data.success === false) {
    const code = data.error_code || (res.status === 404 || res.status >= 500 ? "BACKEND_UNAVAILABLE" : "REVERSE_GEOCODING_FAILED");
    const msg =
      code === "BACKEND_UNAVAILABLE"
        ? "Reverse geocoding endpoint is unavailable right now. Your GPS coordinates are preserved."
        : data.detail || data.error || "Unable to reverse-geocode detected GPS coordinates. Please enter your area manually.";
    const err = new Error(msg) as Error & { code?: string };
    err.code = code;
    throw err;
  }
  return {
    latitude,
    longitude,
    street_address: data.street_address || "",
    address: data.formatted_address || "",
    area: data.area || data.locality || "",
    locality: data.locality || data.area || "",
    city: data.city || "",
    district: data.district || "",
    state: data.state || "",
    postal_code: data.postal_code || "",
    country: data.country || "India",
    location_source: "GPS",
    provider: data.provider || "nominatim"
  };
}

export async function autocompleteLocations(query: string, city?: string): Promise<GeocodeSuggestion[]> {
  if (!query || query.trim().length < 2) return [];
  const qs = new URLSearchParams({ q: query.trim() });
  if (city?.trim()) qs.set("city", city.trim());
  const res = await fetch(`/api/location/geocode?${qs.toString()}`, { cache: "no-store" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || data.error || "Location search unavailable.");
  }
  return Array.isArray(data.results) ? data.results : [];
}

export async function forwardGeocodeAddress(fields: {
  query?: string;
  street_address?: string;
  locality?: string;
  city?: string;
  district?: string;
  state?: string;
  postal_code?: string;
  country?: string;
}): Promise<PatientLocationState> {
  const res = await fetch("/api/location/geocode", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode: "forward", ...fields }),
    cache: "no-store"
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail?.message || data.detail || data.error || "Could not resolve coordinates for this address.");
  }
  return {
    latitude: Number(data.latitude),
    longitude: Number(data.longitude),
    address: data.formatted_address || "",
    street_address: fields.street_address || "",
    area: data.area || data.locality || fields.locality || "",
    locality: fields.locality || data.locality || data.area || "",
    city: fields.city || data.city || "",
    district: fields.district || data.district || "",
    state: fields.state || data.state || "",
    postal_code: fields.postal_code || data.postal_code || "",
    country: fields.country || data.country || "India",
    location_source: "MANUAL",
    provider: data.provider || "nominatim"
  };
}

export async function fetchSavedPatientLocation(): Promise<PatientLocationState | null> {
  const res = await fetch("/api/patient/location", {
    cache: "no-store",
    credentials: "include",
    headers: getAuthHeaders()
  });
  if (res.status === 401 || res.status === 403) {
    return null;
  }
  if (!res.ok) {
    return null;
  }
  const data = await res.json().catch(() => null);
  if (!data || !data.has_location || data.latitude == null || data.longitude == null) {
    return null;
  }
  return {
    latitude: Number(data.latitude),
    longitude: Number(data.longitude),
    address: data.address || "",
    street_address: data.street_address || "",
    house_flat: data.house_flat || "",
    area: data.area || data.locality || "",
    locality: data.locality || "",
    city: data.city || "",
    district: data.district || "",
    state: data.state || "",
    postal_code: data.postal_code || "",
    country: data.country || "",
    location_source: data.location_source || "REGISTERED_ADDRESS",
    is_temporary: false,
    accuracy: data.current_accuracy ?? null,
    detected_at: data.current_detected_at ?? null,
    updated_at: data.location_updated_at ?? null
  };
}

export async function persistPatientLocation(loc: PatientLocationState): Promise<PatientLocationState> {
  const payload = { ...loc, save_to_profile: loc.save_to_profile !== false };
  const res = await fetch("/api/patient/location", {
    method: "PUT",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...getAuthHeaders() },
    body: JSON.stringify(payload),
    cache: "no-store"
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail?.message || data.detail || data.error || "Failed to save patient location.");
  }
  const saved = data.location || loc;
  return {
    ...loc,
    latitude: Number(saved.latitude ?? loc.latitude),
    longitude: Number(saved.longitude ?? loc.longitude),
    address: saved.address || loc.address,
    locality: saved.locality ?? loc.locality,
    city: saved.city ?? loc.city,
    district: saved.district ?? loc.district,
    state: saved.state ?? loc.state,
    country: saved.country ?? loc.country,
    postal_code: saved.postal_code ?? loc.postal_code,
    location_source: saved.location_source || loc.location_source,
    is_temporary: false,
    updated_at: saved.location_updated_at || new Date().toISOString()
  };
}

export function formatNearbyBannerLabel(loc: Partial<PatientLocationState> | null | undefined): string {
  if (!loc) return "";
  const primary = loc.locality || loc.area || loc.city || "";
  const secondary =
    loc.state && loc.state.toLowerCase() !== primary.toLowerCase()
      ? loc.state
      : loc.city && loc.city.toLowerCase() !== primary.toLowerCase()
        ? loc.city
        : "";
  return [primary, secondary].filter(Boolean).join(", ") || loc.address || `${loc.latitude?.toFixed(4)}, ${loc.longitude?.toFixed(4)}`;
}

export function formatShortLocationLabel(loc: Partial<PatientLocationState> | null | undefined): string {
  if (!loc) return "";
  const primary = loc.locality || loc.area || loc.city;
  const parts = [primary, loc.city && loc.city !== primary ? loc.city : "", loc.district && loc.district !== loc.city ? loc.district : "", loc.state].filter(Boolean);
  return parts.slice(0, 3).join(", ") || loc.address || `${loc.latitude?.toFixed(4)}, ${loc.longitude?.toFixed(4)}`;
}
