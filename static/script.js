// Esri Satellite Imagery Layer (Free)
const osm = L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
  attribution: '&copy; OpenStreetMap contributors'
});

const esriSat = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', {
  attribution: 'Tiles © Esri'
});

const map = L.map('map', {
  center: [20, 0],
  zoom: 2,
  layers: [esriSat]
});

L.control.layers({
  "Satellite": esriSat,
  "Street": osm
}).addTo(map);

// Store the current building polygon
let buildingPolygon = null;

map.on('click', async function(e) {
  const { lat, lng } = e.latlng;
  document.getElementById("result").innerHTML = `<p>🔍 Analyzing location... (${lat.toFixed(4)}, ${lng.toFixed(4)})</p>`;

  // Remove previous building outline if it exists
  if (buildingPolygon) {
    map.removeLayer(buildingPolygon);
    buildingPolygon = null;
  }

  try {
    const response = await fetch("/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ lat, lon: lng })
    });

    if (!response.ok) {
      throw new Error(`Server error: ${response.status}`);
    }

    const data = await response.json();

    if (data.error) {
      throw new Error(data.error);
    }

    // Draw building outline if coordinates are available
    if (data.building_coords && data.building_coords.length > 0) {
      buildingPolygon = L.polygon(data.building_coords, {
        color: '#ff7800',
        weight: 3,
        fillColor: '#ffaa00',
        fillOpacity: 0.3
      }).addTo(map);
      
      // Zoom to fit the building
      map.fitBounds(buildingPolygon.getBounds(), { padding: [50, 50] });
    }

    // Format monthly data nicely
    const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    const monthlyData = data.monthly_kWh.map((kwh, i) => `${months[i]}: ${kwh}`).join(' | ');

    document.getElementById("result").innerHTML = `
      <h3> Location: ${lat.toFixed(4)}, ${lng.toFixed(4)}</h3>
      <p><b> Roof Area:</b> ${data.area_m2.toLocaleString()} m²</p>
      <p><b> System Capacity:</b> ${data.capacity_kW.toLocaleString()} kW</p>
      <p><b> Tilt:</b> ${data.tilt}° | <b>Azimuth:</b> ${data.azimuth}°</p>
      <p><b> Annual Output:</b> ${data.annual_kWh.toLocaleString()} kWh/year</p>
      <hr style="margin: 15px 0;">
      <p><b> Monthly Production (kWh):</b></p>
      <p style="font-size: 0.9em; line-height: 1.6;">${monthlyData}</p>
      ${data.building_coords ? '<p style="color: green; margin-top: 10px;">✓ Building detected and outlined on map</p>' : '<p style="color: orange; margin-top: 10px;">⚠ No building found - using estimated roof area</p>'}
    `;
  } catch (error) {
    console.error('Analysis error:', error);
    document.getElementById("result").innerHTML = `
      <p style="color: red;"> <b>Error:</b> ${error.message}</p>
      <p style="font-size: 0.9em;">Please try clicking on a different location or check the console for details.</p>
    `;
  }
});