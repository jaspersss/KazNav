(() => {
  // State
  let indexItems = [];
  const siteCache = new Map();
  let currentSite = null;
  let currentBuilding = null;
  let sitePolygonLayer = null;

  // Map & Layers
  const map = L.map("map", { zoomControl: true }).setView([52.1326, 5.2913], 7);
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
  }).addTo(map);

  const siteLayer = L.layerGroup().addTo(map);
  const gpsLayer = L.layerGroup().addTo(map);

  let gpsWatchId = null;

  // DOM Elements
  const dataStatusEl = document.getElementById("dataStatus");
  const searchInput = document.getElementById("searchInput");
  const clearSearchBtn = document.getElementById("clearSearchBtn");
  const kazerneSelect = document.getElementById("kazerneSelect");
  const resultsSection = document.getElementById("resultsSection");
  const resultsCount = document.getElementById("resultsCount");
  const resultsList = document.getElementById("resultsList");
  const detailPanel = document.getElementById("detailPanel");
  const backToResultsBtn = document.getElementById("backToResultsBtn");
  const detailKazerne = document.getElementById("detailKazerne");
  const detailTitle = document.getElementById("detailTitle");
  const detailMeta = document.getElementById("detailMeta");
  const coordsBox = document.getElementById("coordsBox");
  const btnGmapsBuilding = document.getElementById("btnGmapsBuilding");
  const btnGps = document.getElementById("btnGps");
  const btnPrint = document.getElementById("btnPrint");
  const printTitle = document.getElementById("printTitle");
  const printInfo = document.getElementById("printInfo");
  const sidebar = document.getElementById("sidebar");
  const mobileToggleBtn = document.getElementById("mobileToggleBtn");

  // Init
  async function init() {
    try {
      const resp = await fetch("./data/index.json");
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      indexItems = data.items || [];

      const updatedDate = data.updated_at
        ? new Date(data.updated_at).toLocaleDateString("nl-NL", {
            day: "numeric",
            month: "short",
            year: "numeric",
          })
        : "onbekend";
      dataStatusEl.textContent = `OSM-data bijgewerkt: ${updatedDate} (${data.total_sites || 0} locaties, ${indexItems.length} gebouwen)`;

      populateKazerneSelect();
      renderResults(indexItems.slice(0, 100));
      if (window.innerWidth <= 768) {
        resultsSection.classList.add("hidden");
      }
    } catch (err) {
      console.error("Fout bij laden index.json:", err);
      dataStatusEl.textContent = "Kon OSM-data niet laden.";
    }
  }

  function populateKazerneSelect() {
    const kazernes = new Map();
    for (const item of indexItems) {
      if (!kazernes.has(item.slug)) {
        kazernes.set(item.slug, item.kazerne);
      }
    }
    const sorted = [...kazernes.entries()].sort((a, b) => a[1].localeCompare(b[1], "nl"));
    for (const [slug, name] of sorted) {
      const opt = document.createElement("option");
      opt.value = slug;
      opt.textContent = name;
      kazerneSelect.appendChild(opt);
    }
  }

  function formatBuildingTitle(item) {
    const parts = [];
    if (item.ref) parts.push(`Gebouw ${item.ref}`);
    if (item.gebouw_naam) parts.push(item.gebouw_naam);
    if (parts.length === 0 && item.huisnummer) {
      const shortHnr = item.huisnummer.includes("-")
        ? item.huisnummer.split("-").slice(1).join("-")
        : item.huisnummer;
      parts.push(`Gebouw ${shortHnr}`);
    }
    if (parts.length === 0) parts.push(`Gebouw (${item.id})`);
    return parts.join(" — ");
  }

  function filterResults() {
    const q = searchInput.value.trim().toLowerCase();
    const selectedSlug = kazerneSelect.value;

    clearSearchBtn.classList.toggle("hidden", q.length === 0);

    const terms = q.split(/\s+/).filter(Boolean);
    const matches = [];

    for (const item of indexItems) {
      if (selectedSlug && item.slug !== selectedSlug) continue;
      if (terms.length > 0) {
        const haystack = `${item.kazerne} ${item.ref} ${item.gebouw_naam} ${item.huisnummer}`.toLowerCase();
        const allMatch = terms.every((t) => haystack.includes(t));
        if (!allMatch) continue;
      }
      matches.push(item);
      if (matches.length >= 150) break;
    }

    matches.sort((a, b) => {
      const aHas = (a.ref || a.gebouw_naam || a.huisnummer) ? 0 : 1;
      const bHas = (b.ref || b.gebouw_naam || b.huisnummer) ? 0 : 1;
      return aHas - bHas;
    });

    renderResults(matches);
  }

  function renderResults(items) {
    resultsCount.textContent =
      items.length === 150 ? "150+ resultaten (verfijn zoekopdracht)" : `${items.length} resultaten`;
    resultsList.innerHTML = "";

    if (items.length === 0) {
      const li = document.createElement("li");
      li.className = "result-item";
      li.textContent = "Geen gebouwen gevonden.";
      resultsList.appendChild(li);
      return;
    }

    const frag = document.createDocumentFragment();
    for (const item of items) {
      const li = document.createElement("li");
      li.className = "result-item";
      li.innerHTML = `
        <div class="result-title">${escapeHtml(formatBuildingTitle(item))}</div>
        <div class="result-sub">${escapeHtml(item.kazerne)}${item.huisnummer ? ` • Huisnr. ${escapeHtml(item.huisnummer)}` : ""}</div>
      `;
      li.addEventListener("click", () => selectBuilding(item));
      frag.appendChild(li);
    }
    resultsList.appendChild(frag);
  }

  async function loadSite(slug) {
    if (siteCache.has(slug)) return siteCache.get(slug);
    const resp = await fetch(`./data/locaties/${encodeURIComponent(slug)}.json`);
    if (!resp.ok) throw new Error(`Kon locatie ${slug} niet laden`);
    const data = await resp.json();
    siteCache.set(slug, data);
    return data;
  }

  async function selectBuilding(indexItem) {
    try {
      const site = await loadSite(indexItem.slug);
      currentSite = site;
      currentBuilding = site.buildings.find((b) => b.id === indexItem.id) || {
        id: indexItem.id,
        name: indexItem.gebouw_naam,
        ref: indexItem.ref,
        housenumber: indexItem.huisnummer,
        lat: indexItem.lat,
        lon: indexItem.lon,
        poly: [],
      };

      resultsSection.classList.add("hidden");
      detailPanel.classList.remove("hidden");

      detailKazerne.textContent = site.name;
      detailTitle.textContent = formatBuildingTitle(indexItem);
      const metaParts = [];
      if (currentBuilding.street || currentBuilding.housenumber) {
        metaParts.push(`${currentBuilding.street || ""} ${currentBuilding.housenumber || ""}`.trim());
      }
      if (currentBuilding.description) metaParts.push(currentBuilding.description);
      detailMeta.textContent = metaParts.join(" • ") || "OpenStreetMap-gebouw";

      drawBuildingOnSite();
    } catch (err) {
      console.error(err);
      alert("Kon locatiegegevens niet laden.");
    }
  }

  async function showSiteOnMap(slug) {
    if (!slug) {
      siteLayer.clearLayers();
      sitePolygonLayer = null;
      return;
    }
    try {
      const site = await loadSite(slug);
      currentSite = site;
      currentBuilding = null;
      drawSiteBuildings(null);
      if (sitePolygonLayer) {
        map.fitBounds(sitePolygonLayer.getBounds().pad(0.08));
      }
    } catch (err) {
      console.error(err);
    }
  }

  function drawSiteBuildings(selectedBuildingId) {
    if (!currentSite) return;
    siteLayer.clearLayers();
    sitePolygonLayer = null;

    // 1. Site contour (hele kazerne)
    if (currentSite.poly && currentSite.poly.length >= 3) {
      sitePolygonLayer = L.polygon(currentSite.poly, {
        color: "#1e3a2f",
        weight: 2,
        opacity: 0.75,
        fillColor: "#1e3a2f",
        fillOpacity: 0.05,
      }).addTo(siteLayer);
    }

    // 2. Alle gebouwen klikbaar op de kaart
    if (currentSite.buildings) {
      for (const b of currentSite.buildings) {
        if (!b.poly || b.poly.length < 3) continue;
        const isSel = b.id === selectedBuildingId;
        const poly = L.polygon(b.poly, {
          color: isSel ? "#ea580c" : "#64748b",
          weight: isSel ? 3 : 1,
          fillColor: isSel ? "#facc15" : "#94a3b8",
          fillOpacity: isSel ? 0.65 : 0.35,
        }).addTo(siteLayer);

        poly.on("click", () => {
          selectBuilding({
            id: b.id,
            kazerne: currentSite.name,
            slug: currentSite.slug,
            gebouw_naam: b.name || "",
            ref: b.ref || "",
            huisnummer: b.housenumber || "",
            lat: b.lat,
            lon: b.lon,
          });
        });
      }
    }
  }

  function drawBuildingOnSite() {
    if (!currentSite || !currentBuilding) return;

    drawSiteBuildings(currentBuilding.id);

    // 3. Building marker
    const bLabel = formatBuildingTitle({
      id: currentBuilding.id,
      ref: currentBuilding.ref,
      gebouw_naam: currentBuilding.name,
      huisnummer: currentBuilding.housenumber,
    });
    L.circleMarker([currentBuilding.lat, currentBuilding.lon], {
      radius: 9,
      color: "#9a3412",
      weight: 2,
      fillColor: "#f97316",
      fillOpacity: 1,
    })
      .bindTooltip(bLabel, { permanent: true, direction: "top", offset: [0, -10] })
      .addTo(siteLayer);

    coordsBox.innerHTML = `
      <strong>Gebouw GPS:</strong> ${currentBuilding.lat.toFixed(5)}, ${currentBuilding.lon.toFixed(5)}
    `;

    btnGmapsBuilding.href = `https://www.google.com/maps/search/?api=1&query=${currentBuilding.lat},${currentBuilding.lon}`;

    // Update Print Header
    printTitle.textContent = `${currentSite.name} — ${bLabel}`;
    printInfo.innerHTML = `
      <strong>Locatie:</strong> ${escapeHtml(currentSite.name)} &nbsp;|&nbsp;
      <strong>Gebouw:</strong> ${escapeHtml(bLabel)} &nbsp;|&nbsp;
      <strong>GPS:</strong> ${currentBuilding.lat.toFixed(5)}, ${currentBuilding.lon.toFixed(5)}
    `;

    // Zoom to building on screen
    map.setView([currentBuilding.lat, currentBuilding.lon], 17);
  }

  function fitWholeSiteForPrint() {
    map.invalidateSize({ animate: false });
    if (sitePolygonLayer) {
      map.fitBounds(sitePolygonLayer.getBounds().pad(0.08), { animate: false });
    } else if (currentBuilding) {
      map.setView([currentBuilding.lat, currentBuilding.lon], 16, { animate: false });
    }
    setTimeout(() => {
      map.invalidateSize({ animate: false });
      if (sitePolygonLayer) {
        map.fitBounds(sitePolygonLayer.getBounds().pad(0.08), { animate: false });
      }
    }, 50);
  }

  // Event Listeners
  searchInput.addEventListener("focus", () => {
    detailPanel.classList.add("hidden");
    resultsSection.classList.remove("hidden");
  });

  searchInput.addEventListener("input", () => {
    detailPanel.classList.add("hidden");
    resultsSection.classList.remove("hidden");
    filterResults();
  });

  kazerneSelect.addEventListener("change", () => {
    filterResults();
    showSiteOnMap(kazerneSelect.value);
    if (window.innerWidth <= 768) {
      detailPanel.classList.add("hidden");
      resultsSection.classList.add("hidden");
    }
  });

  map.on("click", () => {
    if (window.innerWidth <= 768) {
      resultsSection.classList.add("hidden");
    }
  });

  clearSearchBtn.addEventListener("click", () => {
    searchInput.value = "";
    filterResults();
    searchInput.focus();
  });

  backToResultsBtn.addEventListener("click", () => {
    detailPanel.classList.add("hidden");
    resultsSection.classList.remove("hidden");
  });

  btnGps.addEventListener("click", () => {
    if (!navigator.geolocation) {
      alert("GPS-locatie wordt niet ondersteund door deze browser.");
      return;
    }

    if (gpsWatchId !== null) {
      navigator.geolocation.clearWatch(gpsWatchId);
      gpsWatchId = null;
      gpsLayer.clearLayers();
      btnGps.classList.remove("active");
      btnGps.textContent = "📍 Mijn locatie (Live GPS)";
      return;
    }

    btnGps.classList.add("active");
    btnGps.textContent = "📍 GPS actief (klik om te stoppen)";

    gpsWatchId = navigator.geolocation.watchPosition(
      (pos) => {
        const { latitude, longitude, accuracy } = pos.coords;
        gpsLayer.clearLayers();
        L.circle([latitude, longitude], {
          radius: accuracy,
          color: "#2563eb",
          fillColor: "#3b82f6",
          fillOpacity: 0.15,
          weight: 1,
        }).addTo(gpsLayer);
        L.circleMarker([latitude, longitude], {
          radius: 7,
          color: "#ffffff",
          weight: 2,
          fillColor: "#2563eb",
          fillOpacity: 1,
        }).addTo(gpsLayer);
      },
      (err) => {
        console.warn("GPS fout:", err);
        alert("Kon GPS-locatie niet ophalen: " + err.message);
      },
      { enableHighAccuracy: true, maximumAge: 5000, timeout: 10000 }
    );
  });

  btnPrint.addEventListener("click", () => {
    if (!currentSite || !currentBuilding) return;
    const bLabel = formatBuildingTitle({
      id: currentBuilding.id,
      ref: currentBuilding.ref,
      gebouw_naam: currentBuilding.name,
      huisnummer: currentBuilding.housenumber,
    });
    window.downloadKazNavPdf(currentSite, currentBuilding, bLabel);
  });

  mobileToggleBtn.addEventListener("click", () => {
    sidebar.classList.toggle("collapsed");
    setTimeout(() => map.invalidateSize(), 150);
  });

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  init();
})();
