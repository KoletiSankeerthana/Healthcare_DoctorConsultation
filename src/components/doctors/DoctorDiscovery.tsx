"use client";

import React, { useState, useMemo, useEffect, useCallback, useRef } from "react";
import Link from "next/link";
import { useSearchParams, useRouter } from "next/navigation";
import { Doctor } from "@/types";
import { SPECIALTIES } from "@/data/specialties";
import { DoctorCard } from "@/components/doctors/DoctorCard";
import { NearbyMap } from "@/components/doctors/NearbyMap";
import { LocationSelectorModal } from "@/components/location/LocationSelectorModal";
import { Button } from "@/components/ui/Button";
import { useAuthUser } from "@/hooks/useAuthUser";
import {
  PatientLocationState,
  NearbyHospitalItem,
  detectBrowserGPS,
  reverseGeocodeCoords,
  crossCheckWithNetworkLocation,
  forwardGeocodeAddress,
  fetchSavedPatientLocation,
  persistPatientLocation,
  formatNearbyBannerLabel,
  getAuthHeaders,
  getTempLocationStorageKey
} from "@/lib/locationClient";
import {
  Search,
  MapPin,
  Filter,
  X,
  SlidersHorizontal,
  RotateCcw,
  Stethoscope,
  Loader2,
  Crosshair,
  Building2,
  ExternalLink,
  List,
  Map as MapIcon,
  AlertCircle,
  CheckCircle2,
  Phone,
  Clock,
  Navigation
} from "lucide-react";

const ANON_LOCATION_STORAGE_KEY = "healvia_guest_selected_location_v1";

function mapNearbyDoctorToCard(d: any): Doctor {
  return {
    id: d.id,
    name: d.name,
    title: d.title || `Consultant ${d.specialty}`,
    avatar: d.avatar || "https://images.unsplash.com/photo-1622253692010-333f2da6031d?auto=format&fit=crop&w=600&q=80",
    specialty: d.specialty,
    specialtySlug: d.specialty_slug || (d.specialty || "").toLowerCase().replace(/ /g, "-"),
    qualifications: Array.isArray(d.qualifications) ? d.qualifications : ["MBBS"],
    experienceYears: Number(d.experience_years || 0),
    rating: Number(d.rating || 0),
    reviewCount: Number(d.review_count || 0),
    consultationFee: Number(
      d.id === "doc-sankeerthana" || d.is_demo || d.isDemo
        ? 1
        : (d.consultation_fee ?? d.consultationFee ?? 0)
    ),
    consultationTypes: Array.isArray(d.consultation_types) ? d.consultation_types : ["online", "in-person"],
    languages: Array.isArray(d.languages) ? d.languages : ["English"],
    clinic: {
      name: d.clinic_name || "Healvia Clinical Practice",
      address: d.clinic_address || "",
      locality: d.clinic_locality || "",
      district: d.clinic_district || "",
      city: d.clinic_city || "",
      state: d.clinic_state || "",
      pincode: d.clinic_pincode || "",
      latitude: d.latitude ?? null,
      longitude: d.longitude ?? null
    },
    latitude: d.latitude ?? null,
    longitude: d.longitude ?? null,
    distance_km: d.distance_km ?? null,
    distance_label: d.distance_label ?? null,
    available_today: Boolean(d.available_today),
    next_available_slot: d.next_available_slot || null,
    today_hours: d.today_hours || null,
    directions_url: d.directions_url || null,
    registrationNumber: d.registration_number || "Verified",
    about: d.about || "",
    expertise: Array.isArray(d.expertise) ? d.expertise : [],
    availability: {
      nextAvailable: d.next_available_slot || (d.available_today ? "Available Today" : "Check Calendar"),
      days: ["Mon", "Tue", "Wed", "Thu", "Fri"],
      slots: d.next_available_slot ? [d.next_available_slot] : []
    },
    verified: Boolean(d.verified),
    featured: Boolean(d.featured),
    is_demo: Boolean(d.is_demo || d.id === "doc-sankeerthana"),
    isDemo: Boolean(d.is_demo || d.id === "doc-sankeerthana"),
    demo_label: d.demo_label || (d.is_demo || d.id === "doc-sankeerthana" ? "Demo Doctor" : null),
    within_search_radius: d.within_search_radius
  };
}

export const DoctorDiscovery: React.FC = () => {
  const searchParams = useSearchParams();
  const router = useRouter();
  const { user, isAuthenticated, loading: authLoading } = useAuthUser();

  const initialQuery = searchParams.get("q") || "";
  const initialSpecialty = searchParams.get("specialty") || "all";
  const initialType = searchParams.get("type") || "all";

  const [searchQuery, setSearchQuery] = useState(initialQuery);
  const [selectedSpecialty, setSelectedSpecialty] = useState(initialSpecialty);
  const [consultType, setConsultType] = useState<"all" | "online" | "in-person">(initialType as any);
  const [experienceFilter, setExperienceFilter] = useState<number>(0);
  const [maxFeeFilter, setMaxFeeFilter] = useState<number>(3000);
  const [minRatingFilter, setMinRatingFilter] = useState<number>(0);
  const [sortBy, setSortBy] = useState<"nearest" | "relevance" | "rating" | "soonest" | "fee_asc">("nearest");
  const [radiusKm, setRadiusKm] = useState<number>(5);
  const [allowBeyondMaxRadius, setAllowBeyondMaxRadius] = useState<boolean>(false);
  const [viewMode, setViewMode] = useState<"list" | "map">("list");
  const [mobileFilterOpen, setMobileFilterOpen] = useState(false);

  // Patient Location State
  const [patientLocation, setPatientLocation] = useState<PatientLocationState | null>(null);
  const [savedProfileLocation, setSavedProfileLocation] = useState<PatientLocationState | null>(null);
  const [locationLoading, setLocationLoading] = useState<boolean>(true);
  const [gpsDetecting, setGpsDetecting] = useState<boolean>(false);
  const [locationError, setLocationError] = useState<string | null>(null);
  const [locationModalOpen, setLocationModalOpen] = useState<boolean>(false);

  const requestSeqRef = useRef(0);
  const abortCtrlRef = useRef<AbortController | null>(null);

  // Discovery Results State
  const [doctors, setDoctors] = useState<Doctor[]>([]);
  const [demoDoctor, setDemoDoctor] = useState<Doctor | null>(null);
  const [radiusUsedKm, setRadiusUsedKm] = useState<number>(5);
  const [isExpanded, setIsExpanded] = useState<boolean>(false);
  const [expansionMessage, setExpansionMessage] = useState<string>("");
  const [diagnosticCode, setDiagnosticCode] = useState<string>("OK");
  const [nextRadiusKm, setNextRadiusKm] = useState<number | null>(null);
  const [isLoadingDoctors, setIsLoadingDoctors] = useState<boolean>(false);
  const [discoveryError, setDiscoveryError] = useState<string | null>(null);

  // Nearby Hospitals & Clinics State
  const [verifiedClinics, setVerifiedClinics] = useState<NearbyHospitalItem[]>([]);
  const [externalHospitals, setExternalHospitals] = useState<NearbyHospitalItem[]>([]);
  const [externalStatus, setExternalStatus] = useState<string>("");
  const [externalErrorCode, setExternalErrorCode] = useState<string>("");
  const [hospitalLoading, setHospitalLoading] = useState<boolean>(false);

  // Load saved patient location from authenticated patient profile on login / mount (no guest or cross-user leakage)
  useEffect(() => {
    if (authLoading) return;
    let active = true;
    abortCtrlRef.current?.abort();

    async function loadInitialLocation() {
      setLocationLoading(true);
      setLocationError(null);
      setPatientLocation(null);
      setSavedProfileLocation(null);
      setDoctors([]);
      setVerifiedClinics([]);
      setExternalHospitals([]);

      const tempKey = getTempLocationStorageKey(isAuthenticated ? user?.id : null);
      let tempOverride: PatientLocationState | null = null;
      if (typeof window !== "undefined") {
        try {
          window.sessionStorage.removeItem(ANON_LOCATION_STORAGE_KEY);
          const rawTemp = window.sessionStorage.getItem(tempKey);
          if (rawTemp) {
            const parsed = JSON.parse(rawTemp);
            if (parsed?.latitude != null && parsed?.longitude != null) {
              tempOverride = { ...parsed, is_temporary: true };
            }
          }
        } catch {}
      }

      try {
        if (isAuthenticated && user?.role === "patient") {
          let resolvedSaved = await fetchSavedPatientLocation();
          if (!resolvedSaved) {
            // If patient profile has saved address text without coordinates, resolve it automatically
            try {
              const profRes = await fetch("/api/patient/profile", {
                cache: "no-store",
                credentials: "include",
                headers: getAuthHeaders()
              });
              if (profRes.ok) {
                const prof = await profRes.json();
                if (prof && (prof.city || prof.locality || prof.postal_code)) {
                  const resolved = await forwardGeocodeAddress({
                    locality: prof.locality || undefined,
                    city: prof.city || undefined,
                    district: prof.district || undefined,
                    state: prof.state || undefined,
                    postal_code: prof.postal_code || undefined,
                    country: prof.country || undefined
                  });
                  resolvedSaved = await persistPatientLocation({
                    ...resolved,
                    location_source: "REGISTERED_ADDRESS",
                    save_to_profile: true
                  }).catch(() => resolved);
                }
              }
            } catch {
              // Fall through cleanly to prompt patient
            }
          }
          if (active && resolvedSaved) {
            setSavedProfileLocation({ ...resolvedSaved, is_temporary: false });
          }
          if (active) {
            setPatientLocation(tempOverride || (resolvedSaved ? { ...resolvedSaved, is_temporary: false } : null));
          }
          return;
        }

        if (!isAuthenticated && tempOverride && active) {
          setPatientLocation(tempOverride);
        }
      } catch {
        // Ignore storage read failure
      } finally {
        if (active) setLocationLoading(false);
      }
    }

    loadInitialLocation();
    return () => {
      active = false;
    };
  }, [authLoading, isAuthenticated, user?.id, user?.role]);

  const loadDiscoveryForCoordinates = useCallback(
    async (loc: PatientLocationState | null) => {
      const reqId = ++requestSeqRef.current;
      abortCtrlRef.current?.abort();
      const ctrl = new AbortController();
      abortCtrlRef.current = ctrl;

      setIsLoadingDoctors(true);
      setDiscoveryError(null);
      // Clear previous location results immediately so old city doctors never remain on screen
      setDoctors([]);
      setDemoDoctor(null);
      setVerifiedClinics([]);
      setExternalHospitals([]);

      try {
        if (!loc) {
          // Prompt patient to set location instead of returning random doctors globally; retain Demo Doctor separately
          try {
            const demoRes = await fetch("/api/doctors?search=Sankeerthana", {
              cache: "no-store",
              signal: ctrl.signal
            });
            if (demoRes.ok && reqId === requestSeqRef.current) {
              const demoList = await demoRes.json();
              const found = Array.isArray(demoList)
                ? demoList.find((d: any) => d.id === "doc-sankeerthana" || d.isDemo || d.is_demo)
                : null;
              if (found) setDemoDoctor(mapNearbyDoctorToCard(found));
            }
          } catch {}
          if (reqId === requestSeqRef.current) {
            setVerifiedClinics([]);
            setExternalHospitals([]);
            setExpansionMessage("");
            setIsExpanded(false);
          }
          return;
        }

        const qs = new URLSearchParams({
          latitude: String(loc.latitude),
          longitude: String(loc.longitude),
          radius_km: String(radiusKm),
          consultation_type: consultType,
          sort_by: sortBy,
          limit: "30",
          allow_beyond_max_radius: String(allowBeyondMaxRadius)
        });
        if (selectedSpecialty !== "all") qs.set("specialty", selectedSpecialty);
        if (searchQuery.trim()) qs.set("search", searchQuery.trim());
        if (experienceFilter > 0) qs.set("min_exp", String(experienceFilter));
        if (maxFeeFilter < 3000) qs.set("max_fee", String(maxFeeFilter));
        if (minRatingFilter > 0) qs.set("min_rating", String(minRatingFilter));

        const res = await fetch(`/api/doctors/nearby?${qs.toString()}`, {
          cache: "no-store",
          signal: ctrl.signal,
          credentials: "include",
          headers: getAuthHeaders()
        });
        if (reqId !== requestSeqRef.current) return;
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          if (res.status === 404 || data.error_code === "BACKEND_ENDPOINT_NOT_FOUND") {
            throw new Error("BACKEND_UNAVAILABLE: Nearby doctor discovery endpoint is missing or backend is restarting. Please retry shortly.");
          }
          if (res.status >= 500 || data.error_code === "BACKEND_UNAVAILABLE" || data.error_code === "BACKEND_TIMEOUT") {
            throw new Error(data.detail || data.error || "BACKEND_UNAVAILABLE: Doctor discovery backend is temporarily unavailable. Please retry shortly.");
          }
          throw new Error(data.detail || data.error || "Unable to search nearby doctors for these coordinates.");
        }

        const mapped = Array.isArray(data.doctors) ? data.doctors.map(mapNearbyDoctorToCard) : [];
        let mappedDemo = data.demo_doctor ? mapNearbyDoctorToCard(data.demo_doctor) : null;
        if (!mappedDemo) {
          try {
            const demoRes = await fetch("/api/doctors?search=Sankeerthana", {
              cache: "no-store",
              signal: ctrl.signal
            });
            if (demoRes.ok) {
              const demoList = await demoRes.json();
              const found = Array.isArray(demoList)
                ? demoList.find((d: any) => d.id === "doc-sankeerthana" || d.isDemo || d.is_demo)
                : null;
              if (found) mappedDemo = mapNearbyDoctorToCard(found);
            }
          } catch {}
        }
        if (reqId !== requestSeqRef.current) return;
        setDemoDoctor(mappedDemo);
        setDoctors(mapped.filter((d: Doctor) => !(d.isDemo || d.is_demo || d.id === "doc-sankeerthana")));
        setRadiusUsedKm(Number(data.radius_used_km || radiusKm));
        setIsExpanded(Boolean(data.is_expanded));
        setExpansionMessage(data.expansion_message || "");
        setDiagnosticCode(data.diagnostic_code || (mapped.length > 0 ? "OK" : "NO_APPROVED_DOCTORS_IN_RADIUS"));
        setNextRadiusKm(data.next_radius_km ?? null);

        // Fetch nearby hospitals & clinics around confirmed coordinates
        setHospitalLoading(true);
        try {
          const hRes = await fetch(
            `/api/hospitals/nearby?latitude=${loc.latitude}&longitude=${loc.longitude}&radius_km=${Math.min(50, Number(data.radius_used_km || radiusKm))}&include_external=true&limit=12`,
            { cache: "no-store", signal: ctrl.signal }
          );
          if (reqId !== requestSeqRef.current) return;
          if (hRes.ok) {
            const hData = await hRes.json();
            setVerifiedClinics(Array.isArray(hData.verified_clinics) ? hData.verified_clinics : []);
            setExternalHospitals(Array.isArray(hData.external_hospitals) ? hData.external_hospitals : []);
            setExternalStatus(hData.external_status || "");
            setExternalErrorCode(hData.external_error_code || "");
          } else {
            setExternalStatus("unavailable");
            setExternalErrorCode("PLACES_UNAVAILABLE");
          }
        } catch {
          if (reqId === requestSeqRef.current) {
            setExternalStatus("unavailable");
            setExternalErrorCode("PLACES_UNAVAILABLE");
          }
        } finally {
          if (reqId === requestSeqRef.current) setHospitalLoading(false);
        }
      } catch (err: any) {
        if (err?.name === "AbortError" || reqId !== requestSeqRef.current) return;
        setDiscoveryError(err.message || "BACKEND_UNAVAILABLE: Location discovery service is temporarily unavailable.");
        try {
          const demoRes = await fetch("/api/doctors?search=Sankeerthana", { cache: "no-store" });
          if (demoRes.ok && reqId === requestSeqRef.current) {
            const demoList = await demoRes.json();
            const found = Array.isArray(demoList)
              ? demoList.find((d: any) => d.id === "doc-sankeerthana" || d.isDemo || d.is_demo)
              : null;
            if (found) setDemoDoctor(mapNearbyDoctorToCard(found));
          }
        } catch {}
      } finally {
        if (reqId === requestSeqRef.current) setIsLoadingDoctors(false);
      }
    },
    [radiusKm, consultType, sortBy, selectedSpecialty, searchQuery, experienceFilter, maxFeeFilter, minRatingFilter, allowBeyondMaxRadius]
  );

  useEffect(() => {
    if (locationLoading) return;
    loadDiscoveryForCoordinates(patientLocation);
    return () => {
      abortCtrlRef.current?.abort();
    };
  }, [locationLoading, patientLocation, loadDiscoveryForCoordinates]);

  const handleConfirmLocation = async (loc: PatientLocationState) => {
    setLocationError(null);
    let finalLoc = loc;
    const tempKey = getTempLocationStorageKey(isAuthenticated ? user?.id : null);

    if (loc.save_to_profile === true && isAuthenticated && user?.role === "patient") {
      try {
        finalLoc = await persistPatientLocation({ ...loc, save_to_profile: true });
        finalLoc = { ...finalLoc, is_temporary: false };
        setSavedProfileLocation(finalLoc);
        if (typeof window !== "undefined") {
          window.sessionStorage.removeItem(tempKey);
        }
      } catch (err: any) {
        setLocationError(err.message || "Could not save location to your profile.");
      }
    } else {
      finalLoc = { ...loc, is_temporary: true, save_to_profile: false };
      if (typeof window !== "undefined") {
        window.sessionStorage.setItem(tempKey, JSON.stringify(finalLoc));
      }
    }
    setAllowBeyondMaxRadius(false);
    setPatientLocation(finalLoc);
  };

  const handleUseCurrentLocation = async () => {
    setGpsDetecting(true);
    setLocationError(null);
    try {
      const gps = await detectBrowserGPS();
      let loc: PatientLocationState;
      try {
        const rev = await reverseGeocodeCoords(gps.latitude, gps.longitude);
        loc = {
          ...rev,
          accuracy: gps.accuracy,
          is_low_accuracy: gps.is_low_accuracy,
          detected_at: gps.timestamp,
          location_source: "GPS",
          save_to_profile: false,
          is_temporary: true
        };
      } catch (revErr: any) {
        setLocationError(
          `REVERSE_GEOCODING_FAILED: ${revErr?.message || "Reverse address lookup failed."} Coordinates (${gps.latitude.toFixed(5)}, ${gps.longitude.toFixed(5)}${gps.accuracy != null ? `, ±${gps.accuracy}m` : ""}) were captured temporarily.`
        );
        loc = {
          latitude: gps.latitude,
          longitude: gps.longitude,
          address: `Detected coordinates (${gps.latitude.toFixed(5)}, ${gps.longitude.toFixed(5)})`,
          locality: "",
          city: "",
          district: "",
          state: "",
          postal_code: "",
          location_source: "GPS",
          save_to_profile: false,
          is_temporary: true,
          accuracy: gps.accuracy,
          is_low_accuracy: gps.is_low_accuracy,
          detected_at: gps.timestamp
        };
      }
      await handleConfirmLocation(await crossCheckWithNetworkLocation(loc));
    } catch (err: any) {
      setLocationError(
        `${err.message || "Location detection failed."} ${savedProfileLocation ? "Using your saved profile location instead." : "Click Change Location to enter your area manually."}`
      );
    } finally {
      setGpsDetecting(false);
    }
  };

  const handleSaveCurrentToProfile = async () => {
    if (!patientLocation || !isAuthenticated || user?.role !== "patient") return;
    setLocationError(null);
    try {
      const saved = await persistPatientLocation({ ...patientLocation, save_to_profile: true });
      const clean = { ...saved, is_temporary: false };
      setSavedProfileLocation(clean);
      setPatientLocation(clean);
      if (typeof window !== "undefined") {
        window.sessionStorage.removeItem(getTempLocationStorageKey(user?.id));
      }
    } catch (err: any) {
      setLocationError(err.message || "Could not save location to your profile.");
    }
  };

  const handleRevertToSavedProfile = () => {
    if (typeof window !== "undefined") {
      window.sessionStorage.removeItem(getTempLocationStorageKey(isAuthenticated ? user?.id : null));
    }
    setLocationError(null);
    setAllowBeyondMaxRadius(false);
    setPatientLocation(savedProfileLocation ? { ...savedProfileLocation, is_temporary: false } : null);
  };

  const filteredDoctors = useMemo(() => {
    const seenIds = new Set<string>();
    return doctors.filter((doc) => {
      if (!doc?.id || seenIds.has(doc.id)) return false;
      seenIds.add(doc.id);
      if (doc.isDemo || doc.is_demo || doc.id === "doc-sankeerthana") return false;
      if (!doc.verified) return false;
      if (searchQuery.trim() && !patientLocation) {
        const q = searchQuery.toLowerCase();
        const hay = `${doc.name} ${doc.specialty} ${doc.clinic?.name || ""} ${doc.clinic?.city || ""} ${doc.clinic?.locality || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      if (selectedSpecialty !== "all" && !patientLocation) {
        if (doc.specialty.toLowerCase() !== selectedSpecialty.toLowerCase() && doc.specialtySlug.toLowerCase() !== selectedSpecialty.toLowerCase()) {
          return false;
        }
      }
      if (consultType !== "all" && !doc.consultationTypes.includes(consultType)) return false;
      if (experienceFilter > 0 && doc.experienceYears < experienceFilter) return false;
      if (doc.consultationFee > maxFeeFilter) return false;
      if (minRatingFilter > 0 && doc.rating < minRatingFilter) return false;
      return true;
    });
  }, [doctors, patientLocation, searchQuery, selectedSpecialty, consultType, experienceFilter, maxFeeFilter, minRatingFilter]);

  const allMapHospitals = useMemo(
    () => [...verifiedClinics, ...externalHospitals],
    [verifiedClinics, externalHospitals]
  );

  const activeFiltersCount = useMemo(() => {
    let count = 0;
    if (searchQuery.trim()) count++;
    if (selectedSpecialty !== "all") count++;
    if (consultType !== "all") count++;
    if (experienceFilter > 0) count++;
    if (maxFeeFilter < 3000) count++;
    if (minRatingFilter > 0) count++;
    return count;
  }, [searchQuery, selectedSpecialty, consultType, experienceFilter, maxFeeFilter, minRatingFilter]);

  const handleClearFilters = () => {
    setSearchQuery("");
    setSelectedSpecialty("all");
    setConsultType("all");
    setExperienceFilter(0);
    setMaxFeeFilter(3000);
    setMinRatingFilter(0);
    setRadiusKm(5);
    setAllowBeyondMaxRadius(false);
    setSortBy("nearest");
    router.replace("/doctors");
  };

  const locationDisplay = formatNearbyBannerLabel(patientLocation);

  return (
    <div className="min-h-screen bg-[#EDF5FA] py-8 lg:py-12 text-left">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 space-y-6">
        {/* Top Heading */}
        <div className="space-y-2">
          <div className="inline-flex items-center gap-2 text-xs font-serif font-semibold uppercase tracking-[0.2em] text-[#258FE5]">
            <Stethoscope className="w-4 h-4" />
            <span>Real-Time Healthcare Discovery</span>
          </div>
          <h1 className="text-3xl sm:text-4xl font-serif font-normal text-[#163B63] tracking-tight">
            Find Doctors Near You
          </h1>
          <p className="text-sm font-serif text-[#526A82] max-w-2xl font-light">
            Discover verified doctors, clinics, and nearby hospitals ranked by actual Haversine distance, specialty relevance, and live slot availability.
          </p>
        </div>

        {/* Location Selector Banner */}
        <div className="p-4 sm:p-5 bg-white rounded-3xl border border-[#D5E4EF] shadow-subtle space-y-3">
          <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
            <div className="flex items-start gap-3">
              <div className="w-10 h-10 rounded-2xl bg-[#EAF5FC] text-[#258FE5] flex items-center justify-center shrink-0">
                <MapPin className="w-5 h-5" />
              </div>
              <div className="space-y-0.5">
                {locationLoading ? (
                  <div className="text-xs text-[#526A82] flex items-center gap-2">
                    <Loader2 className="w-3.5 h-3.5 animate-spin text-[#258FE5]" />
                    <span>Checking saved patient location...</span>
                  </div>
                ) : patientLocation ? (
                  <>
                    <div className="text-sm font-semibold text-[#163B63] flex flex-wrap items-center gap-2">
                      <span>
                        Showing doctors near <span className="text-[#258FE5]">{locationDisplay}</span>
                      </span>
                      <span className={`text-[10px] px-2 py-0.5 rounded-full font-semibold border ${
                        patientLocation.is_temporary
                          ? "bg-amber-50 text-amber-800 border-amber-200"
                          : "bg-[#EAF5FC] text-[#258FE5] border-[#258FE5]/25"
                      }`}>
                        {patientLocation.is_temporary
                          ? patientLocation.location_source === "GPS"
                            ? "Current GPS (Temporary)"
                            : "Temporary Search"
                          : "Saved Profile Location"}
                      </span>
                    </div>
                    <div className="text-[11px] text-[#526A82] flex flex-wrap items-center gap-x-3 gap-y-0.5">
                      <span>Source: {patientLocation.location_source === "GPS" ? "Live GPS" : "Saved Profile Address"}</span>
                      <span className="font-mono">
                        {patientLocation.latitude.toFixed(5)}, {patientLocation.longitude.toFixed(5)}
                      </span>
                      {patientLocation.accuracy != null && (
                        <span
                          className={
                            patientLocation.is_low_accuracy || patientLocation.accuracy > 1000
                              ? "text-amber-700 font-semibold"
                              : ""
                          }
                        >
                          {patientLocation.is_low_accuracy || patientLocation.accuracy > 1000
                            ? `Approx. network fix (±${(patientLocation.accuracy / 1000).toFixed(1)} km — refine via Change Location if needed)`
                            : `Accuracy: ±${patientLocation.accuracy}m`}
                        </span>
                      )}
                      {patientLocation.postal_code && <span>PIN: {patientLocation.postal_code}</span>}
                    </div>
                  </>
                ) : (
                  <>
                    <div className="text-sm font-semibold text-[#163B63]">
                      Set your location to discover verified doctors nearby
                    </div>
                    <p className="text-xs text-[#526A82]">
                      Use your saved profile address, detect live GPS, or enter a city/locality manually.
                    </p>
                  </>
                )}
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {patientLocation?.is_temporary && isAuthenticated && user?.role === "patient" && (
                <>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={handleSaveCurrentToProfile}
                  >
                    Save to Profile
                  </Button>
                  {savedProfileLocation && (
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={handleRevertToSavedProfile}
                    >
                      Use Saved Profile
                    </Button>
                  )}
                </>
              )}
              <Button
                type="button"
                variant="primary"
                size="sm"
                onClick={handleUseCurrentLocation}
                isLoading={gpsDetecting}
                leftIcon={<Crosshair className="w-3.5 h-3.5" />}
              >
                Use Current Location
              </Button>
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={() => setLocationModalOpen(true)}
                leftIcon={<MapPin className="w-3.5 h-3.5" />}
              >
                Change Location
              </Button>
            </div>
          </div>

          {patientLocation?.network_mismatch && (
            <div className="p-3.5 rounded-2xl bg-amber-50 border border-amber-300 text-xs text-amber-950 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div className="flex items-start gap-2">
                <AlertCircle className="w-4 h-4 text-amber-700 shrink-0 mt-0.5" />
                <div>
                  <span className="font-semibold">Possible cached desktop Wi-Fi/hotspot location:</span>{" "}
                  Browser Wi-Fi reported <strong>{formatNearbyBannerLabel(patientLocation) || "this spot"}</strong>
                  {patientLocation.accuracy != null ? ` (±${patientLocation.accuracy}m)` : ""}, while your live network IP points near{" "}
                  <strong>
                    {formatNearbyBannerLabel(patientLocation.network_mismatch.suggested)}
                    {patientLocation.network_mismatch.suggested.postal_code
                      ? ` (${patientLocation.network_mismatch.suggested.postal_code})`
                      : ""}
                  </strong>{" "}
                  ({patientLocation.network_mismatch.distance_km} km away).
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2 shrink-0">
                <Button
                  type="button"
                  variant="primary"
                  size="sm"
                  onClick={() =>
                    handleConfirmLocation({
                      ...patientLocation.network_mismatch!.suggested,
                      is_temporary: true,
                      save_to_profile: false
                    })
                  }
                >
                  Use {patientLocation.network_mismatch.suggested.locality || patientLocation.network_mismatch.suggested.city}
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setLocationModalOpen(true)}
                >
                  Enter Exact Area / PIN
                </Button>
              </div>
            </div>
          )}

          {locationError && (
            <div className="p-3 rounded-2xl bg-amber-50 border border-amber-200 text-xs text-amber-900 flex items-center justify-between gap-3">
              <div className="flex items-start gap-2">
                <AlertCircle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                <span>{locationError}</span>
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setLocationModalOpen(true)}
                className="shrink-0 text-xs"
              >
                Enter Manually
              </Button>
            </div>
          )}
        </div>

        {/* Search, Mode & Radius Bar */}
        <div className="p-3 bg-white rounded-3xl border border-[#D5E4EF] shadow-subtle flex flex-col lg:flex-row gap-3 items-center">
          <div className="flex items-center gap-2.5 px-4 py-1.5 flex-1 w-full">
            <Search className="w-4 h-4 text-[#526A82] shrink-0" />
            <input
              type="text"
              placeholder="Search doctor name, specialty, symptom, or clinic..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full bg-transparent text-sm text-[#0F172A] placeholder:text-[#94A3B8] focus:outline-none"
            />
            {searchQuery && (
              <button onClick={() => setSearchQuery("")} className="p-1 rounded-full text-[#526A82] hover:bg-[#F1F5F9]">
                <X className="w-3.5 h-3.5" />
              </button>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2 w-full lg:w-auto px-2 justify-between lg:justify-end">
            <div className="flex items-center gap-1.5 text-xs">
              <span className="text-[#526A82] font-medium">Radius:</span>
              <select
                value={radiusKm}
                onChange={(e) => {
                  setAllowBeyondMaxRadius(false);
                  setRadiusKm(Number(e.target.value));
                }}
                className="bg-[#F5F9FC] border border-[#D5E4EF] rounded-xl px-2.5 py-1.5 text-xs font-semibold text-[#163B63]"
              >
                <option value={5}>Within 5 km</option>
                <option value={10}>Within 10 km</option>
                <option value={25}>Within 25 km</option>
                <option value={50}>Within 50 km</option>
              </select>
            </div>

            <div className="inline-flex rounded-xl border border-[#D5E4EF] p-0.5 bg-[#F5F9FC]">
              <button
                type="button"
                onClick={() => setViewMode("list")}
                className={`inline-flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors ${viewMode === "list" ? "bg-[#258FE5] text-white" : "text-[#526A82]"}`}
              >
                <List className="w-3.5 h-3.5" /> List
              </button>
              <button
                type="button"
                onClick={() => setViewMode("map")}
                className={`inline-flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors ${viewMode === "map" ? "bg-[#258FE5] text-white" : "text-[#526A82]"}`}
              >
                <MapIcon className="w-3.5 h-3.5" /> Map
              </button>
            </div>

            <button
              type="button"
              onClick={() => setMobileFilterOpen(!mobileFilterOpen)}
              className="lg:hidden flex items-center gap-1.5 px-3 py-2 rounded-xl border border-[#D5E4EF] text-xs font-semibold text-[#163B63]"
            >
              <SlidersHorizontal className="w-3.5 h-3.5 text-[#258FE5]" />
              <span>Filters {activeFiltersCount > 0 ? `(${activeFiltersCount})` : ""}</span>
            </button>
          </div>
        </div>

        {/* Main Sidebar + Results */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
          {/* Sidebar Filters */}
          <aside className={`lg:col-span-4 xl:col-span-3 rounded-3xl bg-white border border-[#D5E4EF] p-6 shadow-subtle space-y-6 ${mobileFilterOpen ? "block" : "hidden lg:block"}`}>
            <div className="flex items-center justify-between pb-3.5 border-b border-[#D5E4EF]">
              <div className="flex items-center gap-2">
                <Filter className="w-4 h-4 text-[#258FE5]" />
                <h3 className="text-xs font-bold text-[#163B63] uppercase tracking-wider">Filter Criteria</h3>
              </div>
              {activeFiltersCount > 0 && (
                <button onClick={handleClearFilters} className="text-xs text-[#258FE5] hover:underline font-semibold">
                  Clear All
                </button>
              )}
            </div>

            {/* Consultation Format */}
            <div className="space-y-2">
              <label className="text-[11px] font-semibold text-[#163B63] uppercase tracking-wider block">
                Consultation Mode
              </label>
              <div className="grid grid-cols-3 gap-1.5">
                {[
                  { label: "All", value: "all" },
                  { label: "Online", value: "online" },
                  { label: "In-Clinic", value: "in-person" }
                ].map((item) => (
                  <button
                    key={item.value}
                    type="button"
                    onClick={() => setConsultType(item.value as any)}
                    className={`py-2 px-2 rounded-xl text-xs font-medium border text-center transition-all ${consultType === item.value
                      ? "bg-[#258FE5] text-white border-[#258FE5] font-semibold"
                      : "bg-white text-[#526A82] border-[#D5E4EF]"
                      }`}
                  >
                    {item.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Specialty */}
            <div className="space-y-2">
              <label className="text-[11px] font-semibold text-[#163B63] uppercase tracking-wider block">
                Specialty
              </label>
              <select
                value={selectedSpecialty}
                onChange={(e) => setSelectedSpecialty(e.target.value)}
                className="w-full h-10 rounded-xl border border-[#D5E4EF] bg-[#FFFFFF] px-3 text-xs text-[#0F172A] focus:outline-none focus:border-[#258FE5]"
              >
                <option value="all">All Specialties</option>
                {SPECIALTIES.map((spec) => (
                  <option key={spec.id} value={spec.name}>
                    {spec.name}
                  </option>
                ))}
              </select>
            </div>

            {/* Experience */}
            <div className="space-y-2">
              <div className="flex justify-between items-center text-xs">
                <label className="font-semibold text-[#163B63] uppercase tracking-wider text-[11px]">Clinical Experience</label>
                <span className="font-semibold text-[#258FE5]">{experienceFilter > 0 ? `${experienceFilter}+ Years` : "Any"}</span>
              </div>
              <div className="flex gap-1.5">
                {[0, 10, 15, 20].map((exp) => (
                  <button
                    key={exp}
                    type="button"
                    onClick={() => setExperienceFilter(exp)}
                    className={`flex-1 py-1.5 rounded-lg text-xs font-medium border text-center ${experienceFilter === exp ? "bg-[#258FE5] text-white border-[#258FE5]" : "bg-white text-[#526A82] border-[#D5E4EF]"}`}
                  >
                    {exp === 0 ? "All" : `${exp}+y`}
                  </button>
                ))}
              </div>
            </div>

            {/* Max Fee */}
            <div className="space-y-2">
              <div className="flex justify-between items-center text-xs">
                <label className="font-semibold text-[#163B63] uppercase tracking-wider text-[11px]">Max Fee</label>
                <span className="font-semibold text-[#258FE5]">₹{maxFeeFilter}</span>
              </div>
              <input
                type="range"
                min="300"
                max="3000"
                step="100"
                value={maxFeeFilter}
                onChange={(e) => setMaxFeeFilter(Number(e.target.value))}
                className="w-full accent-[#258FE5] cursor-pointer"
              />
            </div>

            {/* Min Rating */}
            <div className="space-y-2">
              <label className="text-[11px] font-semibold text-[#163B63] uppercase tracking-wider block">Minimum Rating</label>
              <div className="flex gap-1.5">
                {[
                  { label: "All", val: 0 },
                  { label: "★ 4.5+", val: 4.5 },
                  { label: "★ 4.8+", val: 4.8 }
                ].map((item) => (
                  <button
                    key={item.label}
                    type="button"
                    onClick={() => setMinRatingFilter(item.val)}
                    className={`flex-1 py-1.5 rounded-lg text-xs font-medium border text-center ${minRatingFilter === item.val ? "bg-[#258FE5] text-white border-[#258FE5]" : "bg-white text-[#526A82] border-[#D5E4EF]"}`}
                  >
                    {item.label}
                  </button>
                ))}
              </div>
            </div>
          </aside>

          {/* Main Results Area */}
          <main className="lg:col-span-8 xl:col-span-9 space-y-6">
            {/* Results Status + Sort */}
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-white p-4 rounded-3xl border border-[#D5E4EF] shadow-subtle">
              <div className="text-xs sm:text-sm font-medium text-[#0F172A] space-y-0.5">
                <div>
                  Showing <strong className="text-[#258FE5] font-semibold">{filteredDoctors.length}</strong> verified doctors
                  {patientLocation && <span> within <strong>{Math.round(radiusUsedKm)} km</strong></span>}
                </div>
                {isExpanded && expansionMessage && (
                  <div className="text-[11px] text-amber-700 font-medium">{expansionMessage}</div>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-2 text-xs">
                {patientLocation && nextRadiusKm && (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => setRadiusKm(nextRadiusKm)}
                    className="text-xs"
                  >
                    Expand to {nextRadiusKm} km
                  </Button>
                )}
                <span className="text-[#526A82] font-medium shrink-0">Sort by:</span>
                <select
                  value={sortBy}
                  onChange={(e) => setSortBy(e.target.value as any)}
                  className="bg-[#FFFFFF] border border-[#D5E4EF] rounded-xl px-3 py-1.5 text-xs font-semibold text-[#163B63]"
                >
                  <option value="nearest">Nearest first</option>
                  <option value="rating">Highest rated</option>
                  <option value="fee_asc">Lowest consultation fee</option>
                  <option value="soonest">Available soonest</option>
                  <option value="relevance">Relevant specialty &amp; nearby</option>
                </select>
              </div>
            </div>

            {discoveryError && (
              <div className="p-4 rounded-2xl bg-rose-50 border border-rose-200 text-xs text-rose-800 flex items-center justify-between gap-3">
                <span>{discoveryError}</span>
                <Button type="button" size="sm" variant="outline" onClick={() => loadDiscoveryForCoordinates(patientLocation)}>
                  Retry
                </Button>
              </div>
            )}

            {viewMode === "map" && (
              <NearbyMap patientLocation={patientLocation} doctors={filteredDoctors} hospitals={allMapHospitals} />
            )}

            {/* Section A: Doctors Near You */}
            <section className="space-y-4">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-xl sm:text-2xl font-serif font-normal text-[#163B63]">
                    Doctors Near You
                  </h2>
                  <p className="text-xs text-[#526A82]">
                    {patientLocation
                      ? `Verified practitioners sorted by real Haversine distance from your selected location.`
                      : `Verified practitioners across Healvia clinics.`}
                  </p>
                </div>
              </div>

              {isLoadingDoctors ? (
                <div className="bg-white rounded-3xl border border-[#D5E4EF] p-16 text-center space-y-3">
                  <Loader2 className="w-8 h-8 text-[#258FE5] animate-spin mx-auto" />
                  <p className="text-xs sm:text-sm text-[#526A82]">Finding verified doctors near your location...</p>
                </div>
              ) : filteredDoctors.length > 0 ? (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                  {filteredDoctors.map((doctor) => (
                    <DoctorCard key={doctor.id} doctor={doctor} />
                  ))}
                </div>
              ) : (
                <div className="bg-white rounded-3xl border border-[#D5E4EF] p-12 text-center space-y-4">
                  <div className="w-14 h-14 rounded-full bg-[#EAF5FC] text-[#258FE5] flex items-center justify-center mx-auto">
                    <Search className="w-7 h-7" />
                  </div>
                  <div>
                    <h3 className="text-xl font-serif font-normal text-[#163B63]">
                      {diagnosticCode === "NO_DOCTOR_COORDINATES"
                        ? "Doctor clinic coordinates not configured"
                        : !patientLocation
                          ? "Enter or detect your location to discover nearby doctors"
                          : `No verified doctors found within ${Math.round(radiusUsedKm)} km`}
                    </h3>
                    <p className="text-xs text-[#526A82] max-w-md mx-auto mt-1.5">
                      {diagnosticCode === "NO_DOCTOR_COORDINATES"
                        ? "Verified practitioners exist in the directory, but none currently have clinic coordinates set for distance ranking."
                        : !patientLocation
                          ? "Save your home location in your Patient Profile or click Change Location above to search doctors near you."
                          : expansionMessage || "No verified doctors found nearby. Try expanding your search radius."}
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center justify-center gap-2">
                    {!patientLocation ? (
                      <>
                        <Button type="button" variant="primary" size="sm" onClick={() => setLocationModalOpen(true)}>
                          Enter / Choose Location
                        </Button>
                        <Button type="button" variant="outline" size="sm" onClick={handleUseCurrentLocation}>
                          Use Current Location
                        </Button>
                        {isAuthenticated && user?.role === "patient" && (
                          <Link href="/patient/profile">
                            <Button type="button" variant="ghost" size="sm">
                              Save in Patient Profile
                            </Button>
                          </Link>
                        )}
                      </>
                    ) : (
                      <>
                        <Button
                          type="button"
                          variant="primary"
                          size="sm"
                          onClick={() => {
                            if (radiusKm < 50) {
                              setRadiusKm(50);
                            } else {
                              setAllowBeyondMaxRadius(true);
                            }
                          }}
                        >
                          {radiusKm < 50 ? "Expand Search Area to 50 km" : "Show Nearest Verified Doctors Any Distance"}
                        </Button>
                        <Button type="button" variant="outline" size="sm" onClick={handleClearFilters} leftIcon={<RotateCcw className="w-3.5 h-3.5" />}>
                          Reset Filters
                        </Button>
                      </>
                    )}
                  </div>
                </div>
              )}
            </section>

            {/* Section B: Demo Doctor (Always available separately for booking walkthrough, never counted as nearby) */}
            {demoDoctor && !isLoadingDoctors && (
              <section className="space-y-4 pt-2">
                <div className="rounded-3xl bg-[#F4FBF9] border border-[#20B8AD]/35 p-5 sm:p-6 space-y-4">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-[#20B8AD]/20 pb-3.5">
                    <div>
                      <div className="flex items-center gap-2">
                        <h2 className="text-xl font-serif font-normal text-[#163B63]">Demo Doctor</h2>
                        <span className="px-2.5 py-0.5 rounded-full text-[10px] font-bold uppercase tracking-wider bg-[#E6F7F5] text-[#0F766E] border border-[#20B8AD]/40">
                          Demo Account • ₹1 Consultation Fee
                        </span>
                      </div>
                      <p className="text-xs text-[#526A82] mt-1">
                        Available for demonstrating end-to-end appointment booking &amp; Cashfree checkout. Displayed separately from nearby GPS doctors.
                      </p>
                    </div>
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                    <DoctorCard doctor={demoDoctor} />
                  </div>
                </div>
              </section>
            )}

            {/* Nearby Hospitals & Clinics Section */}
            <section className="space-y-4 pt-4">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <div>
                  <h2 className="text-2xl font-serif font-normal text-[#163B63]">Nearby Hospitals &amp; Clinics</h2>
                  <p className="text-xs text-[#526A82]">
                    Healvia-verified practice clinics are strictly separated from external OpenStreetMap directory listings.
                  </p>
                </div>
                {patientLocation && (
                  <span className="text-[11px] text-[#526A82]">Data &copy; OpenStreetMap contributors</span>
                )}
              </div>

              {!patientLocation ? (
                <div className="bg-white rounded-3xl border border-[#D5E4EF] p-6 text-xs text-[#526A82] flex items-center justify-between gap-3">
                  <span>Set your location above to discover nearby Healvia clinics and local hospitals.</span>
                  <Button type="button" size="sm" variant="secondary" onClick={() => setLocationModalOpen(true)}>
                    Select Location
                  </Button>
                </div>
              ) : hospitalLoading ? (
                <div className="bg-white rounded-3xl border border-[#D5E4EF] p-8 text-center text-xs text-[#526A82]">
                  <Loader2 className="w-5 h-5 text-[#258FE5] animate-spin mx-auto mb-2" />
                  Loading nearby hospitals and clinics...
                </div>
              ) : (
                <div className="space-y-4">
                  {verifiedClinics.length > 0 && (
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                      {verifiedClinics.map((h) => (
                        <div key={h.id} className="bg-white rounded-2xl border border-[#D5E4EF] p-4 space-y-2 shadow-subtle">
                          <div className="flex items-start justify-between gap-2">
                            <div className="flex items-center gap-2 min-w-0">
                              <Building2 className="w-4 h-4 text-[#0D9488] shrink-0" />
                              <h3 className="font-semibold text-sm text-[#163B63] truncate">{h.name}</h3>
                            </div>
                            <span className="shrink-0 inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
                              <CheckCircle2 className="w-3 h-3" /> Healvia Verified
                            </span>
                          </div>
                          <p className="text-xs text-[#526A82]">{h.address}</p>
                          <div className="flex flex-wrap items-center justify-between gap-2 pt-1 text-xs">
                            <span className="font-semibold text-[#258FE5]">{h.distance_km} km away</span>
                            {h.specialties && h.specialties.length > 0 && (
                              <span className="text-[11px] text-[#526A82] truncate">{h.specialties.slice(0, 3).join(", ")}</span>
                            )}
                            <a
                              href={h.google_maps_directions_url || h.directions_url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex items-center gap-1 text-[#258FE5] font-semibold hover:underline"
                            >
                              <Navigation className="w-3 h-3" /> Directions
                            </a>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}

                  {externalHospitals.length > 0 ? (
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                      {externalHospitals.map((h) => (
                        <div key={h.id} className="bg-white rounded-2xl border border-[#D5E4EF] p-4 space-y-2">
                          <div className="flex items-start justify-between gap-2">
                            <h3 className="font-semibold text-sm text-[#163B63]">{h.name}</h3>
                            <span className="shrink-0 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-amber-50 text-amber-800 border border-amber-200">
                              External Listing — Not Verified by Healvia
                            </span>
                          </div>
                          <p className="text-xs text-[#526A82]">{h.address}</p>
                          <div className="flex flex-wrap items-center gap-3 text-[11px] text-[#526A82]">
                            <span className="font-semibold text-[#258FE5]">{h.distance_km} km away</span>
                            {h.phone && (
                              <span className="inline-flex items-center gap-1"><Phone className="w-3 h-3" /> {h.phone}</span>
                            )}
                            {h.opening_hours && (
                              <span className="inline-flex items-center gap-1"><Clock className="w-3 h-3" /> {h.opening_hours}</span>
                            )}
                            <a
                              href={h.google_maps_directions_url || h.directions_url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex items-center gap-1 text-[#258FE5] font-semibold hover:underline ml-auto"
                            >
                              Directions <ExternalLink className="w-3 h-3" />
                            </a>
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : verifiedClinics.length === 0 && (
                    <div className="bg-white rounded-2xl border border-[#D5E4EF] p-5 text-xs text-[#526A82]">
                      {externalErrorCode === "PLACES_UNAVAILABLE" || externalStatus === "unavailable"
                        ? "External places provider (OpenStreetMap Overpass) is temporarily unreachable — Healvia-verified clinic directory remains unaffected."
                        : "Places provider returned no hospital or clinic results within this radius."}
                    </div>
                  )}
                </div>
              )}
            </section>
          </main>
        </div>
      </div>

      <LocationSelectorModal
        isOpen={locationModalOpen}
        onClose={() => setLocationModalOpen(false)}
        initialLocation={patientLocation}
        onConfirmLocation={handleConfirmLocation}
        isAuthenticated={Boolean(isAuthenticated && user?.role === "patient")}
      />
    </div>
  );
};
