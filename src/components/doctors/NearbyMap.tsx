"use client";

import React, { useEffect, useRef } from "react";
import "leaflet/dist/leaflet.css";
import { Doctor } from "@/types";
import { NearbyHospitalItem, PatientLocationState } from "@/lib/locationClient";

interface NearbyMapProps {
  patientLocation: PatientLocationState | null;
  doctors: Doctor[];
  hospitals: NearbyHospitalItem[];
}

function escapeHtml(raw: string): string {
  return String(raw || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export const NearbyMap: React.FC<NearbyMapProps> = ({ patientLocation, doctors, hospitals }) => {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<any>(null);
  const layerGroupRef = useRef<any>(null);

  useEffect(() => {
    let cancelled = false;
    async function initMap() {
      if (!containerRef.current || !patientLocation) return;
      const L = (await import("leaflet")).default;
      if (cancelled || !containerRef.current) return;

      if (!mapRef.current) {
        mapRef.current = L.map(containerRef.current, {
          center: [patientLocation.latitude, patientLocation.longitude],
          zoom: 12,
          scrollWheelZoom: true
        });
        L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
          attribution: "&copy; OpenStreetMap contributors",
          maxZoom: 19
        }).addTo(mapRef.current);
        layerGroupRef.current = L.layerGroup().addTo(mapRef.current);
      }

      const map = mapRef.current;
      const group = layerGroupRef.current;
      group.clearLayers();

      const bounds: [number, number][] = [[patientLocation.latitude, patientLocation.longitude]];

      // Patient marker
      const patIcon = L.divIcon({
        className: "healvia-pat-marker",
        html: `<div style="width:18px;height:18px;border-radius:9999px;background:#258FE5;border:3px solid #ffffff;box-shadow:0 0 0 4px rgba(37,143,229,0.28);"></div>`,
        iconSize: [18, 18],
        iconAnchor: [9, 9]
      });
      L.marker([patientLocation.latitude, patientLocation.longitude], { icon: patIcon })
        .addTo(group)
        .bindPopup(
          `<div style="font-family:sans-serif;font-size:12px;">
             <strong>Your Location</strong><br/>
             ${escapeHtml(patientLocation.locality || patientLocation.city || patientLocation.address || "Detected Position")}<br/>
             <span style="color:#64748B;">${patientLocation.latitude.toFixed(4)}, ${patientLocation.longitude.toFixed(4)}</span>
           </div>`
        );

      // Doctor markers
      doctors.forEach((doc) => {
        const dLat = doc.latitude ?? doc.clinic?.latitude;
        const dLng = doc.longitude ?? doc.clinic?.longitude;
        if (dLat == null || dLng == null) return;
        bounds.push([dLat, dLng]);

        const docIcon = L.divIcon({
          className: "healvia-doc-marker",
          html: `<div style="padding:3px 8px;border-radius:9999px;background:#163B63;color:#ffffff;font-size:11px;font-weight:700;border:2px solid #20B8AD;white-space:nowrap;box-shadow:0 2px 6px rgba(15,23,42,0.25);">Dr • ${doc.distance_km != null ? `${doc.distance_km} km` : ""}</div>`,
          iconSize: [84, 24],
          iconAnchor: [42, 12]
        });

        const availLine = doc.available_today
          ? `Available today (${escapeHtml(doc.next_available_slot || "Slots open")})`
          : doc.next_available_slot
          ? `Next slot: ${escapeHtml(doc.next_available_slot)}`
          : "Check calendar for slots";

        L.marker([dLat, dLng], { icon: docIcon })
          .addTo(group)
          .bindPopup(
            `<div style="font-family:sans-serif;font-size:12px;min-width:190px;">
               <div style="font-weight:700;color:#163B63;">${escapeHtml(doc.name)} ${doc.verified ? "✓" : ""}</div>
               <div style="color:#258FE5;font-weight:600;margin-top:2px;">${escapeHtml(doc.specialty)}</div>
               <div style="color:#475569;margin-top:4px;">${escapeHtml(doc.clinic?.name || "")} • ${escapeHtml(doc.clinic?.locality || doc.clinic?.city || "")}</div>
               ${doc.distance_km != null ? `<div style="color:#0F766E;font-weight:600;margin-top:4px;">${doc.distance_km} km away</div>` : ""}
               <div style="color:#475569;margin-top:2px;">${availLine}</div>
               <div style="margin-top:8px;">
                 <a href="/doctor/${encodeURIComponent(doc.id)}" style="display:inline-block;padding:5px 10px;background:#258FE5;color:#fff;border-radius:9999px;text-decoration:none;font-weight:600;font-size:11px;">View Profile</a>
               </div>
             </div>`
          );
      });

      // Hospital / clinic markers
      hospitals.forEach((h) => {
        if (h.latitude == null || h.longitude == null) return;
        bounds.push([h.latitude, h.longitude]);
        const isVerified = h.verified_by_healvia;
        const hIcon = L.divIcon({
          className: "healvia-hosp-marker",
          html: `<div style="width:22px;height:22px;border-radius:6px;background:${isVerified ? "#0D9488" : "#475569"};color:#fff;font-size:12px;font-weight:800;display:flex;align-items:center;justify-content:center;border:2px solid #fff;box-shadow:0 2px 6px rgba(0,0,0,0.25);">H</div>`,
          iconSize: [22, 22],
          iconAnchor: [11, 11]
        });

        L.marker([h.latitude, h.longitude], { icon: hIcon })
          .addTo(group)
          .bindPopup(
            `<div style="font-family:sans-serif;font-size:12px;min-width:190px;">
               <div style="font-weight:700;color:#163B63;">${escapeHtml(h.name)}</div>
               <div style="font-size:10px;font-weight:700;color:${isVerified ? "#0F766E" : "#B45309"};margin-top:2px;">${escapeHtml(h.verification_status)}</div>
               <div style="color:#475569;margin-top:4px;">${escapeHtml(h.address)}</div>
               <div style="color:#0F766E;font-weight:600;margin-top:4px;">${h.distance_km} km away</div>
               ${h.phone ? `<div style="color:#475569;margin-top:2px;">Tel: ${escapeHtml(h.phone)}</div>` : ""}
               <div style="margin-top:6px;">
                 <a href="${escapeHtml(h.google_maps_directions_url || h.directions_url)}" target="_blank" rel="noopener noreferrer" style="color:#258FE5;font-weight:600;text-decoration:underline;">Get Directions</a>
               </div>
             </div>`
          );
      });

      if (bounds.length > 1) {
        map.fitBounds(bounds, { padding: [36, 36], maxZoom: 14 });
      } else {
        map.setView([patientLocation.latitude, patientLocation.longitude], 13);
      }
    }

    initMap();
    return () => {
      cancelled = true;
    };
  }, [patientLocation, doctors, hospitals]);

  useEffect(() => {
    return () => {
      if (mapRef.current) {
        mapRef.current.remove();
        mapRef.current = null;
      }
    };
  }, []);

  if (!patientLocation) {
    return (
      <div className="rounded-3xl bg-white border border-[#D5E4EF] p-10 text-center text-xs text-[#526A82]">
        Set your GPS or manual location to render nearby doctors, clinics, and hospitals on the map.
      </div>
    );
  }

  return (
    <div className="rounded-3xl bg-white border border-[#D5E4EF] overflow-hidden shadow-subtle">
      <div className="px-4 py-2.5 bg-[#F5F9FC] border-b border-[#D5E4EF] flex flex-wrap items-center justify-between gap-2 text-[11px] text-[#526A82]">
        <div className="flex flex-wrap items-center gap-4">
          <span className="inline-flex items-center gap-1.5"><span className="w-3 h-3 rounded-full bg-[#258FE5] inline-block" /> Your Location</span>
          <span className="inline-flex items-center gap-1.5"><span className="w-3 h-3 rounded-full bg-[#163B63] border border-[#20B8AD] inline-block" /> Verified Doctor</span>
          <span className="inline-flex items-center gap-1.5"><span className="w-3 h-3 rounded bg-[#0D9488] inline-block" /> Healvia Clinic</span>
          <span className="inline-flex items-center gap-1.5"><span className="w-3 h-3 rounded bg-[#475569] inline-block" /> External Hospital (Unverified)</span>
        </div>
        <span>Map data &copy; OpenStreetMap contributors</span>
      </div>
      <div ref={containerRef} className="w-full h-[420px] z-0" />
    </div>
  );
};
