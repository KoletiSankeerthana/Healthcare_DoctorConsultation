"use client";

import React, { useState, useEffect, useCallback } from "react";
import { MapPin, Crosshair, Building2, CheckCircle2, AlertCircle, Loader2, Search } from "lucide-react";
import { Button } from "@/components/ui/Button";
import {
  detectBrowserGPS,
  reverseGeocodeCoords,
  forwardGeocodeAddress,
  autocompleteLocations,
  getAuthHeaders,
  GeocodeSuggestion
} from "@/lib/locationClient";

interface PracticeLocationPanelProps {
  doctorId: string;
  initialClinic?: {
    name?: string;
    address?: string;
    locality?: string;
    city?: string;
    district?: string;
    state?: string;
    country?: string;
    pincode?: string;
    latitude?: number | null;
    longitude?: number | null;
  };
  initialConsultationTypes?: string[];
  onSaved?: () => void;
}

export const PracticeLocationPanel: React.FC<PracticeLocationPanelProps> = ({
  doctorId,
  initialClinic,
  initialConsultationTypes = ["online", "in-person"],
  onSaved
}) => {
  const [clinicName, setClinicName] = useState(initialClinic?.name || "");
  const [facilityType, setFacilityType] = useState<"clinic" | "hospital">("clinic");
  const [address, setAddress] = useState(initialClinic?.address || "");
  const [locality, setLocality] = useState(initialClinic?.locality || "");
  const [city, setCity] = useState(initialClinic?.city || "");
  const [district, setDistrict] = useState(initialClinic?.district || "");
  const [stateName, setStateName] = useState(initialClinic?.state || "");
  const [countryName, setCountryName] = useState(initialClinic?.country || "India");
  const [pincode, setPincode] = useState(initialClinic?.pincode || "");
  const [latitude, setLatitude] = useState<string>(
    initialClinic?.latitude != null ? String(initialClinic.latitude) : ""
  );
  const [longitude, setLongitude] = useState<string>(
    initialClinic?.longitude != null ? String(initialClinic.longitude) : ""
  );
  const [consultationTypes, setConsultationTypes] = useState<string[]>(initialConsultationTypes);
  const [savedLocationsCount, setSavedLocationsCount] = useState<number>(0);

  const [searchQuery, setSearchQuery] = useState("");
  const [suggestions, setSuggestions] = useState<GeocodeSuggestion[]>([]);
  const [loading, setLoading] = useState(false);
  const [gpsLoading, setGpsLoading] = useState(false);
  const [geocoding, setGeocoding] = useState(false);
  const [saving, setSaving] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const loadPracticeLocations = useCallback(async () => {
    if (!doctorId) return;
    setLoading(true);
    try {
      const res = await fetch(`/api/doctors/${encodeURIComponent(doctorId)}/location`, {
        cache: "no-store",
        credentials: "include",
        headers: getAuthHeaders()
      });
      if (res.ok) {
        const data = await res.json();
        const locs = Array.isArray(data.locations) ? data.locations : [];
        setSavedLocationsCount(locs.length);
        const primary = locs.find((l: any) => l.is_primary) || locs[0];
        if (primary) {
          setClinicName(primary.clinic_name || initialClinic?.name || "");
          setFacilityType((primary.facility_type === "hospital" ? "hospital" : "clinic"));
          setAddress(primary.address || "");
          setLocality(primary.locality || "");
          setCity(primary.city || "");
          setDistrict(primary.district || "");
          setStateName(primary.state || "");
          setCountryName(primary.country || "India");
          setPincode(primary.pincode || primary.postal_code || "");
          if (primary.latitude != null) setLatitude(String(primary.latitude));
          if (primary.longitude != null) setLongitude(String(primary.longitude));
        }
      }
    } catch {
      // Keep initial clinic props if fetch fails
    } finally {
      setLoading(false);
    }
  }, [doctorId, initialClinic?.name]);

  useEffect(() => {
    loadPracticeLocations();
  }, [loadPracticeLocations]);

  useEffect(() => {
    if (!searchQuery || searchQuery.trim().length < 2) {
      setSuggestions([]);
      return;
    }
    const t = setTimeout(async () => {
      try {
        const results = await autocompleteLocations(searchQuery, city || undefined);
        setSuggestions(results.slice(0, 5));
      } catch {
        setSuggestions([]);
      }
    }, 300);
    return () => clearTimeout(t);
  }, [searchQuery, city]);

  const handleUseCurrentGPS = async () => {
    setGpsLoading(true);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      const gps = await detectBrowserGPS();
      setLatitude(String(gps.latitude));
      setLongitude(String(gps.longitude));
      try {
        const rev = await reverseGeocodeCoords(gps.latitude, gps.longitude);
        if (rev.address && !address.trim()) setAddress(rev.address);
        if (rev.locality) setLocality(rev.locality);
        if (rev.city) setCity(rev.city);
        if (rev.district) setDistrict(rev.district);
        if (rev.state) setStateName(rev.state);
        if (rev.postal_code) setPincode(rev.postal_code);
      } catch {
        // Coordinates are still captured cleanly
      }
      setSuccessMsg(`GPS coordinates captured (${gps.latitude.toFixed(4)}, ${gps.longitude.toFixed(4)}). Review and click Save Practice Location.`);
    } catch (err: any) {
      setErrorMsg(err?.message || "Could not detect browser GPS. Please enter your clinic address manually.");
    } finally {
      setGpsLoading(false);
    }
  };

  const handleGeocodeAddress = async () => {
    if (!address.trim() && !locality.trim() && !city.trim()) {
      setErrorMsg("Enter clinic street, locality, or city before resolving coordinates.");
      return;
    }
    setGeocoding(true);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      const geo = await forwardGeocodeAddress({
        street_address: address,
        locality,
        city,
        district,
        state: stateName,
        postal_code: pincode
      });
      setLatitude(String(geo.latitude));
      setLongitude(String(geo.longitude));
      if (!locality && geo.locality) setLocality(geo.locality);
      if (!city && geo.city) setCity(geo.city);
      if (!district && geo.district) setDistrict(geo.district);
      if (!stateName && geo.state) setStateName(geo.state);
      if (!pincode && geo.postal_code) setPincode(geo.postal_code);
      setSuccessMsg(`Resolved practice coordinates: ${geo.latitude.toFixed(4)}, ${geo.longitude.toFixed(4)}`);
    } catch (err: any) {
      setErrorMsg(err?.message || "Could not resolve coordinates for this practice address.");
    } finally {
      setGeocoding(false);
    }
  };

  const toggleConsultationType = (mode: string) => {
    setConsultationTypes((prev) =>
      prev.includes(mode) ? prev.filter((m) => m !== mode) : [...prev, mode]
    );
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setSuccessMsg(null);

    if (!clinicName.trim() || !city.trim()) {
      setErrorMsg("Clinic/Hospital name and City are required.");
      return;
    }

    const parsedLat = latitude.trim() ? Number(latitude) : undefined;
    const parsedLng = longitude.trim() ? Number(longitude) : undefined;
    if ((parsedLat !== undefined && !Number.isFinite(parsedLat)) || (parsedLng !== undefined && !Number.isFinite(parsedLng))) {
      setErrorMsg("Latitude and Longitude must be valid decimal numbers.");
      return;
    }

    setSaving(true);
    try {
      const res = await fetch(`/api/doctors/${encodeURIComponent(doctorId)}/location`, {
        method: "PUT",
        headers: { "Content-Type": "application/json", ...getAuthHeaders() },
        credentials: "include",
        body: JSON.stringify({
          clinic_name: clinicName.trim(),
          facility_type: facilityType,
          clinic_address: address.trim(),
          clinic_locality: locality.trim(),
          clinic_city: city.trim(),
          clinic_district: district.trim(),
          clinic_state: stateName.trim(),
          clinic_country: countryName.trim() || "India",
          clinic_pincode: pincode.trim(),
          latitude: parsedLat,
          longitude: parsedLng,
          consultation_types: consultationTypes.length > 0 ? consultationTypes : ["online", "in-person"]
        })
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.detail || data.error || "Failed to update practice location.");
      }
      const resolvedLat = data.latitude ?? data.clinic?.latitude;
      const resolvedLng = data.longitude ?? data.clinic?.longitude;
      if (resolvedLat != null) setLatitude(String(resolvedLat));
      if (resolvedLng != null) setLongitude(String(resolvedLng));
      setSuccessMsg(
        `Practice location saved & geocoded (${Number(resolvedLat).toFixed(4)}, ${Number(resolvedLng).toFixed(4)}). Nearby patient searches will immediately reflect this address.`
      );
      if (onSaved) onSaved();
    } catch (err: any) {
      setErrorMsg(err?.message || "Failed to save practice location.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="rounded-[32px] bg-white border border-[#D5E4EF] p-7 sm:p-8 shadow-subtle space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-4 border-b border-[#D5E4EF]">
        <div className="flex items-center gap-2.5">
          <Building2 className="w-5 h-5 text-[#258FE5]" />
          <div>
            <h2 className="text-xl font-serif font-normal text-[#163B63]">
              Practice Clinic & Hospital Location
            </h2>
            <p className="text-xs text-[#526A82]">
              Only your public clinic/hospital address is used for patient discovery — never your personal residential address.
            </p>
          </div>
        </div>
        {savedLocationsCount > 0 && (
          <span className="px-3 py-1 rounded-full bg-[#EAF5FC] text-[#163B63] border border-[#D5E4EF] text-[11px] font-semibold">
            {savedLocationsCount} Registered Practice Location{savedLocationsCount > 1 ? "s" : ""}
          </span>
        )}
      </div>

      {loading ? (
        <div className="py-10 text-center text-xs text-[#526A82]">Loading clinic coordinates...</div>
      ) : (
        <form onSubmit={handleSave} className="space-y-5">
          {/* Quick Search / GPS Helper */}
          <div className="p-4 rounded-2xl bg-[#F5F9FC] border border-[#D5E4EF] space-y-3">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <span className="text-xs font-semibold text-[#163B63] flex items-center gap-1.5">
                <Search className="w-3.5 h-3.5 text-[#258FE5]" />
                Quick Clinic Area Lookup or Current GPS
              </span>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleUseCurrentGPS}
                disabled={gpsLoading}
                className="text-xs border-[#258FE5] text-[#258FE5]"
                leftIcon={gpsLoading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Crosshair className="w-3.5 h-3.5" />}
              >
                {gpsLoading ? "Detecting GPS..." : "Detect Clinic GPS"}
              </Button>
            </div>

            <div className="relative">
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search town, locality, or clinic area (e.g. Mahabalipuram, Adyar, Tiruporur)..."
                className="w-full px-3.5 py-2.5 rounded-xl border border-[#DCE6EF] bg-white text-xs focus:outline-none focus:border-[#258FE5]"
              />
              {suggestions.length > 0 && (
                <div className="absolute z-20 left-0 right-0 mt-1 bg-white border border-[#DCE6EF] rounded-xl shadow-lg max-h-48 overflow-y-auto">
                  {suggestions.map((s, idx) => (
                    <button
                      key={`${s.lat}-${s.lng}-${idx}`}
                      type="button"
                      onClick={() => {
                        setLocality(s.locality || s.area || s.name || "");
                        setCity(s.city || "");
                        setDistrict(s.district || "");
                        setStateName(s.state || "");
                        setPincode(s.postal_code || "");
                        setLatitude(String(s.lat));
                        setLongitude(String(s.lng));
                        setSearchQuery("");
                        setSuggestions([]);
                      }}
                      className="w-full text-left px-3 py-2 text-xs hover:bg-[#F5F9FC] border-b last:border-b-0 border-[#EDF4F9]"
                    >
                      <div className="font-semibold text-[#163B63]">{s.name || s.locality || s.city}</div>
                      <div className="text-[11px] text-[#526A82]">{s.formatted}</div>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs">
            <div className="space-y-1">
              <label className="font-semibold text-[#163B63]">Clinic / Hospital Name *</label>
              <input
                type="text"
                value={clinicName}
                onChange={(e) => setClinicName(e.target.value)}
                placeholder="e.g. Shore Care Clinic / Tiruporur Medical Centre"
                className="w-full px-3.5 py-2.5 rounded-xl border border-[#DCE6EF] bg-[#F5F9FC] focus:bg-white focus:outline-none focus:border-[#258FE5]"
              />
            </div>

            <div className="space-y-1">
              <label className="font-semibold text-[#163B63]">Facility Type</label>
              <select
                value={facilityType}
                onChange={(e) => setFacilityType(e.target.value === "hospital" ? "hospital" : "clinic")}
                className="w-full px-3.5 py-2.5 rounded-xl border border-[#DCE6EF] bg-[#F5F9FC] focus:bg-white focus:outline-none focus:border-[#258FE5]"
              >
                <option value="clinic">Medical Clinic</option>
                <option value="hospital">Hospital</option>
              </select>
            </div>

            <div className="space-y-1 sm:col-span-2">
              <label className="font-semibold text-[#163B63]">Clinic Street Address *</label>
              <input
                type="text"
                value={address}
                onChange={(e) => setAddress(e.target.value)}
                placeholder="Building, street road, landmark"
                className="w-full px-3.5 py-2.5 rounded-xl border border-[#DCE6EF] bg-[#F5F9FC] focus:bg-white focus:outline-none focus:border-[#258FE5]"
              />
            </div>

            <div className="space-y-1">
              <label className="font-semibold text-[#163B63]">Area / Locality / Town</label>
              <input
                type="text"
                value={locality}
                onChange={(e) => setLocality(e.target.value)}
                placeholder="e.g. East Raja Street, Kelambakkam"
                className="w-full px-3.5 py-2.5 rounded-xl border border-[#DCE6EF] bg-[#F5F9FC] focus:bg-white focus:outline-none focus:border-[#258FE5]"
              />
            </div>

            <div className="space-y-1">
              <label className="font-semibold text-[#163B63]">City / Town *</label>
              <input
                type="text"
                value={city}
                onChange={(e) => setCity(e.target.value)}
                placeholder="e.g. Mahabalipuram"
                className="w-full px-3.5 py-2.5 rounded-xl border border-[#DCE6EF] bg-[#F5F9FC] focus:bg-white focus:outline-none focus:border-[#258FE5]"
              />
            </div>

            <div className="space-y-1">
              <label className="font-semibold text-[#163B63]">District</label>
              <input
                type="text"
                value={district}
                onChange={(e) => setDistrict(e.target.value)}
                placeholder="e.g. Chengalpattu"
                className="w-full px-3.5 py-2.5 rounded-xl border border-[#DCE6EF] bg-[#F5F9FC] focus:bg-white focus:outline-none focus:border-[#258FE5]"
              />
            </div>

            <div className="space-y-1">
              <label className="font-semibold text-[#163B63]">State, Country &amp; Pincode</label>
              <div className="grid grid-cols-3 gap-2">
                <input
                  type="text"
                  value={stateName}
                  onChange={(e) => setStateName(e.target.value)}
                  placeholder="Tamil Nadu"
                  className="w-full px-3 py-2.5 rounded-xl border border-[#DCE6EF] bg-[#F5F9FC] focus:bg-white focus:outline-none focus:border-[#258FE5]"
                />
                <input
                  type="text"
                  value={countryName}
                  onChange={(e) => setCountryName(e.target.value)}
                  placeholder="India"
                  className="w-full px-3 py-2.5 rounded-xl border border-[#DCE6EF] bg-[#F5F9FC] focus:bg-white focus:outline-none focus:border-[#258FE5]"
                />
                <input
                  type="text"
                  value={pincode}
                  onChange={(e) => setPincode(e.target.value)}
                  placeholder="603104"
                  className="w-full px-3 py-2.5 rounded-xl border border-[#DCE6EF] bg-[#F5F9FC] focus:bg-white focus:outline-none focus:border-[#258FE5]"
                />
              </div>
            </div>

            <div className="space-y-1">
              <label className="font-semibold text-[#163B63]">Latitude</label>
              <input
                type="text"
                value={latitude}
                onChange={(e) => setLatitude(e.target.value)}
                placeholder="Auto-geocoded on save if empty"
                className="w-full px-3.5 py-2.5 rounded-xl border border-[#DCE6EF] bg-[#F5F9FC] font-mono focus:bg-white focus:outline-none focus:border-[#258FE5]"
              />
            </div>

            <div className="space-y-1">
              <label className="font-semibold text-[#163B63]">Longitude</label>
              <input
                type="text"
                value={longitude}
                onChange={(e) => setLongitude(e.target.value)}
                placeholder="Auto-geocoded on save if empty"
                className="w-full px-3.5 py-2.5 rounded-xl border border-[#DCE6EF] bg-[#F5F9FC] font-mono focus:bg-white focus:outline-none focus:border-[#258FE5]"
              />
            </div>
          </div>

          {/* Consultation modes */}
          <div className="space-y-2 text-xs">
            <div className="font-semibold text-[#163B63]">Supported Consultation Modes at This Practice</div>
            <div className="flex flex-wrap gap-2">
              {[
                { id: "in-person", label: "In-Person Clinic Visit" },
                { id: "online", label: "Video Consultation" }
              ].map((m) => (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => toggleConsultationType(m.id)}
                  className={`px-3 py-1.5 rounded-xl border font-semibold transition-all ${
                    consultationTypes.includes(m.id)
                      ? "bg-[#163B63] text-white border-[#163B63]"
                      : "bg-white text-[#526A82] border-[#DCE6EF]"
                  }`}
                >
                  {m.label}
                </button>
              ))}
            </div>
          </div>

          {errorMsg && (
            <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs flex items-center gap-2">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{errorMsg}</span>
            </div>
          )}

          {successMsg && (
            <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 shrink-0" />
              <span>{successMsg}</span>
            </div>
          )}

          <div className="flex flex-wrap items-center gap-3 pt-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={handleGeocodeAddress}
              disabled={geocoding}
              leftIcon={geocoding ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <MapPin className="w-3.5 h-3.5" />}
            >
              {geocoding ? "Geocoding Address..." : "Resolve Coordinates From Address"}
            </Button>
            <Button
              type="submit"
              variant="primary"
              size="md"
              isLoading={saving}
              className="bg-[#258FE5] hover:bg-[#163B63] text-white"
            >
              Save Practice Location
            </Button>
          </div>
        </form>
      )}
    </div>
  );
};
