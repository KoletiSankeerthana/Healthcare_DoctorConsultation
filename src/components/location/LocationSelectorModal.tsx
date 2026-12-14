"use client";

import React, { useState, useEffect } from "react";
import { Modal } from "@/components/ui/Modal";
import { Button } from "@/components/ui/Button";
import {
  Crosshair,
  Search,
  MapPin,
  CheckCircle2,
  AlertCircle,
  Loader2
} from "lucide-react";
import {
  PatientLocationState,
  GeocodeSuggestion,
  detectBrowserGPS,
  reverseGeocodeCoords,
  crossCheckWithNetworkLocation,
  fetchNetworkIpLocation,
  autocompleteLocations,
  forwardGeocodeAddress
} from "@/lib/locationClient";

interface LocationSelectorModalProps {
  isOpen: boolean;
  onClose: () => void;
  initialLocation?: PatientLocationState | null;
  onConfirmLocation: (location: PatientLocationState) => Promise<void> | void;
  isAuthenticated?: boolean;
}

export const LocationSelectorModal: React.FC<LocationSelectorModalProps> = ({
  isOpen,
  onClose,
  initialLocation,
  onConfirmLocation,
  isAuthenticated = false
}) => {
  const [gpsLoading, setGpsLoading] = useState(false);
  const [gpsError, setGpsError] = useState<string | null>(null);
  const [gpsCandidate, setGpsCandidate] = useState<PatientLocationState | null>(null);

  const [searchQuery, setSearchQuery] = useState("");
  const [suggestions, setSuggestions] = useState<GeocodeSuggestion[]>([]);
  const [searching, setSearching] = useState(false);
  const [geoError, setGeoError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const [houseFlat, setHouseFlat] = useState(initialLocation?.house_flat || "");
  const [streetAddress, setStreetAddress] = useState(initialLocation?.street_address || "");
  const [locality, setLocality] = useState(initialLocation?.locality || "");
  const [city, setCity] = useState(initialLocation?.city || "");
  const [district, setDistrict] = useState(initialLocation?.district || "");
  const [stateVal, setStateVal] = useState(initialLocation?.state || "");
  const [countryVal, setCountryVal] = useState(initialLocation?.country || "India");
  const [postalCode, setPostalCode] = useState(initialLocation?.postal_code || "");
  const [saveToProfile, setSaveToProfile] = useState(false);
  const [selectedCoords, setSelectedCoords] = useState<{ lat: number; lng: number } | null>(
    initialLocation?.latitude != null && initialLocation?.longitude != null
      ? { lat: initialLocation.latitude, lng: initialLocation.longitude }
      : null
  );

  useEffect(() => {
    if (isOpen) {
      setSaveToProfile(false);
    }
    if (isOpen && initialLocation) {
      setHouseFlat(initialLocation.house_flat || "");
      setStreetAddress(initialLocation.street_address || "");
      setLocality(initialLocation.locality || "");
      setCity(initialLocation.city || "");
      setDistrict(initialLocation.district || "");
      setStateVal(initialLocation.state || "");
      setCountryVal(initialLocation.country || "India");
      setPostalCode(initialLocation.postal_code || "");
      setSelectedCoords(
        initialLocation.latitude != null && initialLocation.longitude != null
          ? { lat: initialLocation.latitude, lng: initialLocation.longitude }
          : null
      );
      setGpsCandidate(null);
      setGpsError(null);
      setGeoError(null);
    }
  }, [isOpen, initialLocation]);

  useEffect(() => {
    if (!isOpen) return;
    const trimmed = searchQuery.trim();
    if (trimmed.length < 2) {
      setSuggestions([]);
      return;
    }
    let active = true;
    const timer = setTimeout(async () => {
      setSearching(true);
      setGeoError(null);
      try {
        const res = await autocompleteLocations(trimmed, city || undefined);
        if (active) setSuggestions(res);
      } catch (err: any) {
        if (active) setGeoError(err.message || "Autocomplete search failed.");
      } finally {
        if (active) setSearching(false);
      }
    }, 300);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [searchQuery, city, isOpen]);

  const handleDetectGps = async () => {
    setGpsLoading(true);
    setGpsError(null);
    setGeoError(null);
    setGpsCandidate(null);
    try {
      const gps = await detectBrowserGPS();
      let candidate: PatientLocationState;
      try {
        const rev = await reverseGeocodeCoords(gps.latitude, gps.longitude);
        candidate = {
          ...rev,
          accuracy: gps.accuracy,
          is_low_accuracy: gps.is_low_accuracy,
          detected_at: gps.timestamp,
          location_source: "GPS"
        };
      } catch (revErr: any) {
        candidate = {
          latitude: gps.latitude,
          longitude: gps.longitude,
          address: `Coordinates: ${gps.latitude.toFixed(5)}, ${gps.longitude.toFixed(5)}`,
          area: "",
          locality: "",
          city: "",
          district: "",
          state: "",
          postal_code: "",
          location_source: "GPS",
          accuracy: gps.accuracy,
          is_low_accuracy: gps.is_low_accuracy,
          detected_at: gps.timestamp
        };
        setGeoError(revErr.message || "Reverse geocoding unavailable — you can still confirm your coordinates or fill area/city below.");
      }
      candidate = await crossCheckWithNetworkLocation(candidate);
      setGpsCandidate(candidate);
      setLocality(candidate.locality);
      setCity(candidate.city);
      setDistrict(candidate.district);
      setStateVal(candidate.state);
      setCountryVal(candidate.country || "India");
      setPostalCode(candidate.postal_code);
      setSelectedCoords({ lat: candidate.latitude, lng: candidate.longitude });
    } catch (err: any) {
      setGpsError(err.message || "Could not read GPS location. Please enter your address manually.");
    } finally {
      setGpsLoading(false);
    }
  };

  const handleUseNetworkIp = async () => {
    setGpsLoading(true);
    setGpsError(null);
    setGeoError(null);
    try {
      const ipLoc = await fetchNetworkIpLocation();
      if (!ipLoc) {
        setGpsError("Could not detect network IP location. Please type your area, village, or PIN code below.");
        return;
      }
      setGpsCandidate(ipLoc);
      setLocality(ipLoc.locality);
      setCity(ipLoc.city);
      setDistrict(ipLoc.district);
      setStateVal(ipLoc.state);
      setCountryVal(ipLoc.country || "India");
      setPostalCode(ipLoc.postal_code);
      setSelectedCoords({ lat: ipLoc.latitude, lng: ipLoc.longitude });
    } finally {
      setGpsLoading(false);
    }
  };

  const handleSelectSuggestion = (s: GeocodeSuggestion) => {
    setSearchQuery(s.formatted_address || s.formatted);
    setLocality(s.locality || s.area || s.name || "");
    setCity(s.city || "");
    setDistrict(s.district || "");
    setStateVal(s.state || "");
    setCountryVal(s.country || "India");
    setPostalCode(s.postal_code || "");
    setSelectedCoords({ lat: s.latitude, lng: s.longitude });
    setGpsCandidate(null);
    setSuggestions([]);
    setGeoError(null);
  };

  const handleSaveManualOrConfirmed = async (e: React.FormEvent) => {
    e.preventDefault();
    setGeoError(null);
    setSaving(true);
    try {
      let resolved: PatientLocationState;
      if (gpsCandidate && selectedCoords && Math.abs(selectedCoords.lat - gpsCandidate.latitude) < 0.0001) {
        resolved = {
          ...gpsCandidate,
          house_flat: houseFlat.trim(),
          street_address: streetAddress.trim(),
          locality: locality.trim() || gpsCandidate.locality,
          area: locality.trim() || gpsCandidate.area,
          city: city.trim() || gpsCandidate.city,
          district: district.trim() || gpsCandidate.district,
          state: stateVal.trim() || gpsCandidate.state,
          country: countryVal.trim() || gpsCandidate.country || "India",
          postal_code: postalCode.trim() || gpsCandidate.postal_code,
          address: [houseFlat, streetAddress, locality || gpsCandidate.locality, city || gpsCandidate.city, district || gpsCandidate.district, stateVal || gpsCandidate.state, postalCode || gpsCandidate.postal_code]
            .map((v) => (v || "").trim())
            .filter(Boolean)
            .join(", ") || gpsCandidate.address,
          location_source: "GPS",
          save_to_profile: isAuthenticated ? saveToProfile : false,
          is_temporary: !(isAuthenticated && saveToProfile)
        };
      } else if (selectedCoords && !searchQuery.trim() && (locality || city)) {
        resolved = {
          latitude: selectedCoords.lat,
          longitude: selectedCoords.lng,
          house_flat: houseFlat.trim(),
          street_address: streetAddress.trim(),
          locality: locality.trim(),
          area: locality.trim(),
          city: city.trim(),
          district: district.trim(),
          state: stateVal.trim(),
          country: countryVal.trim() || "India",
          postal_code: postalCode.trim(),
          address: [houseFlat, streetAddress, locality, city, district, stateVal, postalCode]
            .map((v) => (v || "").trim())
            .filter(Boolean)
            .join(", "),
          location_source: "MANUAL",
          save_to_profile: isAuthenticated ? saveToProfile : false,
          is_temporary: !(isAuthenticated && saveToProfile)
        };
      } else {
        if (!locality.trim() && !city.trim() && !postalCode.trim() && !searchQuery.trim() && !streetAddress.trim()) {
          throw new Error("Please select an address suggestion or enter your area, city, or postal code.");
        }
        resolved = await forwardGeocodeAddress({
          query: searchQuery.trim() || undefined,
          street_address: [houseFlat, streetAddress].filter(Boolean).join(", ") || undefined,
          locality: locality.trim() || undefined,
          city: city.trim() || undefined,
          district: district.trim() || undefined,
          state: stateVal.trim() || undefined,
          country: countryVal.trim() || undefined,
          postal_code: postalCode.trim() || undefined
        });
        resolved.house_flat = houseFlat.trim();
        resolved.street_address = streetAddress.trim();
        resolved.save_to_profile = isAuthenticated ? saveToProfile : false;
        resolved.is_temporary = !(isAuthenticated && saveToProfile);
        if (resolved.locality || resolved.city) {
          resolved.address = [houseFlat, streetAddress, resolved.locality, resolved.city, resolved.district, resolved.state, resolved.postal_code]
            .map((v) => (v || "").trim())
            .filter(Boolean)
            .join(", ") || resolved.address;
        }
      }

      await onConfirmLocation(resolved);
      onClose();
    } catch (err: any) {
      setGeoError(err.message || "Could not verify location coordinates.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      title="Set Your Location"
      description="Use live GPS coordinates or enter your address to find nearby verified doctors, clinics, and hospitals."
      size="lg"
      className="bg-white"
    >
      <div className="space-y-5 text-left text-xs pt-2">
        {/* Option A: GPS Detection */}
        <div className="p-4 rounded-2xl bg-[#F5F9FC] border border-[#D5E4EF] space-y-3">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <h4 className="font-semibold text-[#163B63] text-sm">Option A: Use Current GPS Location</h4>
              <p className="text-[11px] text-[#526A82]">
                Captures high-accuracy device coordinates and reverse-geocodes your area, district, and city.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2 shrink-0">
              <Button
                type="button"
                variant="primary"
                size="sm"
                onClick={handleDetectGps}
                isLoading={gpsLoading}
                leftIcon={<Crosshair className="w-3.5 h-3.5" />}
              >
                Use My Current Location
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleUseNetworkIp}
                disabled={gpsLoading}
                title="Helpful on desktop computers when Wi-Fi caches a moved router"
              >
                Use Network Area
              </Button>
            </div>
          </div>

          {gpsError && (
            <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 flex items-start gap-2">
              <AlertCircle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
              <span>{gpsError}</span>
            </div>
          )}

          {gpsCandidate && (
            <div
              className={`p-3 rounded-xl border space-y-1 ${
                gpsCandidate.is_low_accuracy
                  ? "bg-amber-50 border-amber-300 text-amber-950"
                  : "bg-emerald-50 border-emerald-200 text-emerald-950"
              }`}
            >
              <div
                className={`flex items-center gap-1.5 font-semibold ${
                  gpsCandidate.is_low_accuracy ? "text-amber-900" : "text-emerald-800"
                }`}
              >
                {gpsCandidate.is_low_accuracy ? (
                  <AlertCircle className="w-4 h-4 shrink-0" />
                ) : (
                  <CheckCircle2 className="w-4 h-4 shrink-0" />
                )}
                <span>
                  {gpsCandidate.is_low_accuracy
                    ? "Approximate Network Location Detected — Verify Area Below"
                    : "GPS Location Detected — Review & Confirm Below"}
                </span>
              </div>
              <div className={gpsCandidate.is_low_accuracy ? "text-[11px] text-amber-900" : "text-[11px] text-emerald-900"}>
                {[gpsCandidate.locality, gpsCandidate.city, gpsCandidate.district, gpsCandidate.state, gpsCandidate.postal_code]
                  .filter(Boolean)
                  .join(", ") || gpsCandidate.address}
              </div>
              <div className={gpsCandidate.is_low_accuracy ? "font-mono text-[10px] text-amber-800" : "font-mono text-[10px] text-emerald-800"}>
                Lat: {gpsCandidate.latitude.toFixed(5)} • Lng: {gpsCandidate.longitude.toFixed(5)}
                {gpsCandidate.accuracy != null ? ` • Accuracy: ±${gpsCandidate.accuracy}m` : ""}
              </div>
              {gpsCandidate.is_low_accuracy && (
                <p className="text-[11px] text-amber-800 pt-0.5">
                  Your browser reported an approximate IP/Wi-Fi fix (&gt;1 km radius). If the detected area does not match where you are, search or edit your locality below before confirming.
                </p>
              )}
              {gpsCandidate.network_mismatch && (
                <div className="mt-2 p-2.5 rounded-lg bg-amber-100/70 border border-amber-300 text-[11px] text-amber-950 space-y-1.5">
                  <div>
                    <strong>Possible cached Wi-Fi/hotspot fix:</strong> Live network IP points to{" "}
                    <strong>
                      {gpsCandidate.network_mismatch.suggested.locality ||
                        gpsCandidate.network_mismatch.suggested.city}
                      {gpsCandidate.network_mismatch.suggested.postal_code
                        ? ` (${gpsCandidate.network_mismatch.suggested.postal_code})`
                        : ""}
                    </strong>{" "}
                    ({gpsCandidate.network_mismatch.distance_km} km away).
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      const sug = gpsCandidate.network_mismatch!.suggested;
                      setGpsCandidate(sug);
                      setLocality(sug.locality);
                      setCity(sug.city);
                      setDistrict(sug.district);
                      setStateVal(sug.state);
                      setCountryVal(sug.country || "India");
                      setPostalCode(sug.postal_code);
                      setSelectedCoords({ lat: sug.latitude, lng: sug.longitude });
                    }}
                    className="px-2.5 py-1 rounded-md bg-amber-900 text-white text-[11px] font-semibold hover:bg-amber-800 transition-colors"
                  >
                    Switch to {gpsCandidate.network_mismatch.suggested.locality || gpsCandidate.network_mismatch.suggested.city}
                  </button>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Option B: Manual / Autocomplete */}
        <form onSubmit={handleSaveManualOrConfirmed} className="space-y-3">
          <div>
            <label className="font-semibold text-[#163B63] block mb-1">
              Option B: Search Area / Town / Postal Code
            </label>
            <div className="relative">
              <div className="flex items-center gap-2 px-3 py-2.5 rounded-xl border border-[#D5E4EF] bg-[#F5F9FC] focus-within:bg-white focus-within:border-[#258FE5]">
                <Search className="w-4 h-4 text-[#526A82] shrink-0" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => {
                    setSearchQuery(e.target.value);
                    setGpsCandidate(null);
                    setSelectedCoords(null);
                  }}
                  placeholder="Type village, area, city, or pincode (e.g., Manampathy 603105, Thiruporur, Velachery)"
                  className="w-full bg-transparent text-xs text-[#0F172A] focus:outline-none"
                />
                {searching && <Loader2 className="w-3.5 h-3.5 animate-spin text-[#258FE5]" />}
              </div>

              {suggestions.length > 0 && (
                <div className="mt-1 max-h-48 overflow-y-auto rounded-xl border border-[#D5E4EF] bg-white shadow-lg divide-y divide-[#EDF5FA] z-50">
                  {suggestions.map((s, idx) => (
                    <button
                      key={`${s.lat}-${s.lng}-${idx}`}
                      type="button"
                      onClick={() => handleSelectSuggestion(s)}
                      className="w-full text-left px-3 py-2.5 hover:bg-[#EAF5FC] flex items-start gap-2 transition-colors"
                    >
                      <MapPin className="w-3.5 h-3.5 text-[#258FE5] shrink-0 mt-0.5" />
                      <div className="min-w-0">
                        <div className="font-semibold text-[#163B63] truncate">{s.name || s.locality || s.city}</div>
                        <div className="text-[11px] text-[#526A82] truncate">{s.formatted_address}</div>
                      </div>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="font-semibold text-[#163B63] block mb-1">House / Flat / Building</label>
              <input
                type="text"
                value={houseFlat}
                onChange={(e) => setHouseFlat(e.target.value)}
                placeholder="House No / Flat / Floor"
                className="w-full px-3 py-2 rounded-xl border border-[#D5E4EF] bg-[#F5F9FC] focus:bg-white focus:outline-none focus:border-[#258FE5]"
              />
            </div>
            <div>
              <label className="font-semibold text-[#163B63] block mb-1">Street Address</label>
              <input
                type="text"
                value={streetAddress}
                onChange={(e) => setStreetAddress(e.target.value)}
                placeholder="Street / Main Road / Landmark"
                className="w-full px-3 py-2 rounded-xl border border-[#D5E4EF] bg-[#F5F9FC] focus:bg-white focus:outline-none focus:border-[#258FE5]"
              />
            </div>
            <div>
              <label className="font-semibold text-[#163B63] block mb-1">Area / Locality *</label>
              <input
                type="text"
                value={locality}
                onChange={(e) => {
                  setLocality(e.target.value);
                  setSelectedCoords(null);
                }}
                placeholder="e.g. Mahabalipuram"
                className="w-full px-3 py-2 rounded-xl border border-[#D5E4EF] bg-[#F5F9FC] focus:bg-white focus:outline-none focus:border-[#258FE5]"
              />
            </div>
            <div>
              <label className="font-semibold text-[#163B63] block mb-1">Town / City *</label>
              <input
                type="text"
                value={city}
                onChange={(e) => {
                  setCity(e.target.value);
                  setSelectedCoords(null);
                }}
                placeholder="e.g. Mahabalipuram or Chennai"
                className="w-full px-3 py-2 rounded-xl border border-[#D5E4EF] bg-[#F5F9FC] focus:bg-white focus:outline-none focus:border-[#258FE5]"
              />
            </div>
            <div>
              <label className="font-semibold text-[#163B63] block mb-1">District</label>
              <input
                type="text"
                value={district}
                onChange={(e) => setDistrict(e.target.value)}
                placeholder="e.g. Chengalpattu"
                className="w-full px-3 py-2 rounded-xl border border-[#D5E4EF] bg-[#F5F9FC] focus:bg-white focus:outline-none focus:border-[#258FE5]"
              />
            </div>
            <div className="grid grid-cols-3 gap-2">
              <div>
                <label className="font-semibold text-[#163B63] block mb-1">State</label>
                <input
                  type="text"
                  value={stateVal}
                  onChange={(e) => setStateVal(e.target.value)}
                  placeholder="Tamil Nadu"
                  className="w-full px-3 py-2 rounded-xl border border-[#D5E4EF] bg-[#F5F9FC] focus:bg-white focus:outline-none focus:border-[#258FE5]"
                />
              </div>
              <div>
                <label className="font-semibold text-[#163B63] block mb-1">Country</label>
                <input
                  type="text"
                  value={countryVal}
                  onChange={(e) => setCountryVal(e.target.value)}
                  placeholder="India"
                  className="w-full px-3 py-2 rounded-xl border border-[#D5E4EF] bg-[#F5F9FC] focus:bg-white focus:outline-none focus:border-[#258FE5]"
                />
              </div>
              <div>
                <label className="font-semibold text-[#163B63] block mb-1">Postal Code</label>
                <input
                  type="text"
                  value={postalCode}
                  onChange={(e) => {
                    setPostalCode(e.target.value);
                    setSelectedCoords(null);
                  }}
                  placeholder="603104"
                  className="w-full px-3 py-2 rounded-xl border border-[#D5E4EF] bg-[#F5F9FC] focus:bg-white focus:outline-none focus:border-[#258FE5]"
                />
              </div>
            </div>
          </div>

          {isAuthenticated && (
            <label className="flex items-center gap-2 text-xs text-[#163B63] cursor-pointer pt-1">
              <input
                type="checkbox"
                checked={saveToProfile}
                onChange={(e) => setSaveToProfile(e.target.checked)}
                className="rounded border-[#D5E4EF] text-[#258FE5] focus:ring-[#258FE5]"
              />
              <span>Also save as my default profile location (unchecked = temporary search only)</span>
            </label>
          )}

          {selectedCoords && (
            <div className="font-mono text-[10px] text-[#258FE5] bg-[#EAF5FC] px-2.5 py-1.5 rounded-lg inline-block">
              Resolved Coordinates: {selectedCoords.lat.toFixed(5)}, {selectedCoords.lng.toFixed(5)}
            </div>
          )}

          {geoError && (
            <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 flex items-start gap-2">
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{geoError}</span>
            </div>
          )}

          <div className="flex items-center justify-between pt-3 border-t border-[#D5E4EF]">
            <span className="text-[11px] text-[#526A82]">
              {isAuthenticated
                ? saveToProfile
                  ? "Will update your saved patient profile location."
                  : "Applies to this search without overwriting your saved profile."
                : "Sign in anytime to save location permanently across sessions."}
            </span>
            <div className="flex items-center gap-2">
              <Button type="button" variant="ghost" size="sm" onClick={onClose}>
                Cancel
              </Button>
              <Button type="submit" variant="primary" size="sm" isLoading={saving}>
                {saveToProfile && isAuthenticated ? "Save & Use Location" : "Use Location"}
              </Button>
            </div>
          </div>
        </form>
      </div>
    </Modal>
  );
};
