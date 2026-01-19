from flask import Flask, render_template, request, jsonify
import requests
import math
from azimuth_cal import (
    haversine_distance,
    calculate_bearing,
    analyze_roof_planes,
    calculate_optimal_tilt,
    estimate_roof_pitch_from_building_type,
    get_best_solar_configuration,
    azimuth_to_direction
)

app = Flask(__name__)

PVWATTS_API_KEY = "hiUQGnlzWeLEHwHVHdZtAOUoMdaNb4o85CFt42W3"

# ====================================================================================
# ENHANCED ANALYSIS ENDPOINT
# ====================================================================================

@app.route("/analyze", methods=["POST"])
def analyze():
    try:
        content = request.get_json()
        lat = content["lat"]
        lon = content["lon"]
        
        # Get user-drawn geometry
        user_area = content.get("area")
        total_area = content.get("total_area")
        shading_loss = content.get("shading_loss", 0)
        roof_coords_raw = content.get("roof_coords")  # [{lat, lng}, ...]
        
        # Convert to standard format
        roof_coords = None
        if roof_coords_raw:
            roof_coords = [(pt['lat'], pt['lng']) for pt in roof_coords_raw]
        
        # Try to get building data from OSM
        building_area, building_coords, building_tags = get_roof_area_enhanced(lat, lon)
        
        # Determine which coordinates to use
        if roof_coords:
            # User drew polygon - use that
            analysis_coords = roof_coords
            if user_area is None:
                user_area = calculate_polygon_area(roof_coords)
                total_area = user_area
        elif building_coords:
            # OSM building found - use that
            analysis_coords = building_coords
            user_area = building_area if user_area is None else user_area
            total_area = building_area if total_area is None else total_area
        else:
            # No geometry available - use defaults
            analysis_coords = None
            user_area = 30.0 if user_area is None else user_area
            total_area = 30.0 if total_area is None else total_area
        
        # ============================================================
        # ENHANCED GEOMETRY ANALYSIS
        # ============================================================
        if analysis_coords and len(analysis_coords) >= 3:
            solar_config = get_best_solar_configuration(
                analysis_coords,
                latitude=lat,
                building_tags=building_tags
            )
            
            primary = solar_config['primary']
            tilt = primary['tilt']
            azimuth = primary['azimuth']
            confidence = primary['confidence']
            geometry_notes = primary['notes']
            
            # Calculate for alternative orientations too - WITH ERROR HANDLING
            alternatives = []
            if 'alternatives' in solar_config:
                for alt in solar_config['alternatives']:
                    try:
                        alt_capacity = area_to_capacity(user_area * alt['relative_roof_area'])
                        
                        # Skip if capacity too small
                        if alt_capacity < 0.05:
                            print(f"Skipping alternative: capacity {alt_capacity} too small")
                            continue
                        
                        alt_pv = call_pvwatts(lat, lon, alt_capacity, alt['tilt'], alt['azimuth'])
                        alternatives.append({
                            'azimuth': alt['azimuth'],
                            'direction': azimuth_to_direction(alt['azimuth']),
                            'tilt': alt['tilt'],
                            'efficiency_factor': alt['efficiency_factor'],
                            'annual_kWh': round(alt_pv["ac_annual"], 2),
                            'relative_area': alt['relative_roof_area']
                        })
                    except Exception as e:
                        print(f"Skipping alternative orientation: {e}")
                        continue  # Skip this alternative instead of crashing
        
        else:
            # Fallback to simple estimate
            tilt = calculate_optimal_tilt(lat)
            azimuth = 180 if lat > 0 else 0
            confidence = 'low'
            geometry_notes = 'Using default configuration - no building geometry available'
            alternatives = []
            solar_config = {'recommendations': []}
        
        # Calculate solar capacity
        usable_area = max(0, user_area - shading_loss)
        capacity = area_to_capacity(usable_area)
        
        # Get PVWatts data for primary configuration
        pv_data = call_pvwatts(lat, lon, capacity, tilt, azimuth)
        
        # Build comprehensive response
        response = {
            # Location & Area
            "lat": lat,
            "lon": lon,
            "area_m2": round(usable_area, 2),
            "total_area_m2": round(total_area, 2),
            "shading_loss_m2": round(shading_loss, 2),
            "shading_percent": round((shading_loss / total_area * 100) if total_area > 0 else 0, 1),
            
            # Primary Configuration
            "tilt": round(tilt, 2),
            "azimuth": round(azimuth, 1),
            "azimuth_direction": azimuth_to_direction(azimuth),
            "capacity_kW": round(capacity, 2),
            
            # Production Data
            "annual_kWh": round(pv_data["ac_annual"], 2),
            "monthly_kWh": [round(x, 2) for x in pv_data["ac_monthly"]],
            
            # Geometry Analysis
            "building_coords": building_coords,
            "geometry_confidence": confidence,
            "geometry_notes": geometry_notes,
            
            # Alternative Configurations
            "alternatives": alternatives,
            
            # Recommendations
            "recommendations": solar_config.get('recommendations', []),
            
            # Additional metadata
            "tilt_source": primary.get('tilt_source', 'latitude_based') if analysis_coords else 'default',
            "efficiency_vs_ideal": primary.get('efficiency_factor', 1.0) if analysis_coords else 1.0
        }
        
        return jsonify(response)
        
    except Exception as e:
        print(f"Analysis error: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({
            "error": "Analysis failed. Please try a different location.",
            "details": str(e)
        }), 500


def get_roof_area_enhanced(lat, lon):
    """
    Enhanced version that also returns building tags for roof type detection
    """
    overpass_url = "https://overpass-api.de/api/interpreter"
    
    query = f"""
    [out:json];
    (
      way["building"](around:50,{lat},{lon});
    );
    out body;
    >;
    out skel qt;
    """
    
    try:
        r = requests.get(overpass_url, params={"data": query}, timeout=15)
        
        if r.status_code != 200:
            return 30.0, None, None
        
        data = r.json()
        elements = data.get("elements", [])
        
        if not elements:
            return 30.0, None, None
        
        nodes = {node["id"]: (node["lat"], node["lon"]) 
                for node in elements if node["type"] == "node"}
        ways = [way for way in elements if way["type"] == "way"]
        
        if not ways:
            return 30.0, None, None
        
        # Find closest building
        closest_building = None
        min_distance = float('inf')
        
        for way in ways:
            if "nodes" not in way:
                continue
            
            coords = []
            for node_id in way["nodes"]:
                if node_id in nodes:
                    coords.append(nodes[node_id])
            
            if len(coords) < 3:
                continue
            
            centroid_lat = sum(c[0] for c in coords) / len(coords)
            centroid_lon = sum(c[1] for c in coords) / len(coords)
            distance = haversine_distance(lat, lon, centroid_lat, centroid_lon)
            
            if distance < min_distance:
                min_distance = distance
                closest_building = {
                    "coords": coords,
                    "area": calculate_polygon_area(coords),
                    "tags": way.get("tags", {})
                }
        
        if closest_building and closest_building["area"] > 0:
            # YOUR PREFERRED FORMAT: Everything in one compact line
            print(f"Found building: {closest_building['area']:.2f} m² (distance: {min_distance:.2f}m)")
            print(f"Building tags: {closest_building['tags']}")
            
            return (closest_building["area"], 
                   closest_building["coords"],
                   closest_building["tags"])
        
    except Exception as e:
        print(f"Overpass Error: {e}")
    
    return 30.0, None, None


def calculate_polygon_area(coords):
    """Calculate area using Shoelace formula"""
    if len(coords) < 3:
        return 0
    
    lat_avg = sum(c[0] for c in coords) / len(coords)
    
    points = []
    for lat, lon in coords:
        x = haversine_distance(lat_avg, coords[0][1], lat_avg, lon)
        y = haversine_distance(coords[0][0], lon, lat, lon)
        points.append((x, y))
    
    area = 0
    for i in range(len(points)):
        j = (i + 1) % len(points)
        area += points[i][0] * points[j][1]
        area -= points[j][0] * points[i][1]
    
    return abs(area) / 2


def area_to_capacity(area_m2):
    """Convert roof area to solar capacity - FIXED: Ensures minimum 0.05 kW"""
    panel_watt = 400
    panel_area = 2.0
    efficiency = 0.75
    panels = (area_m2 * efficiency) / panel_area
    capacity = (panels * panel_watt) / 1000.0
    return max(0.05, capacity)  # ⬅️ FIXED: Prevent 422 errors from tiny systems


def call_pvwatts(lat, lon, capacity, tilt, azimuth):
    """Call PVWatts API - FIXED: Added validation to prevent 422 errors"""
    
    # ⬅️ FIXED: Validate inputs before sending to API
    capacity = max(0.05, min(capacity, 1000000))  # Clamp to valid range
    tilt = max(0, min(tilt, 90))  # Ensure 0-90 degrees
    azimuth = azimuth % 360  # Ensure 0-360 degrees
    
    url = "https://developer.nrel.gov/api/pvwatts/v6.json"
    params = {
        "api_key": PVWATTS_API_KEY,
        "lat": lat,
        "lon": lon,
        "system_capacity": capacity,
        "tilt": tilt,
        "azimuth": azimuth,
        "losses": 14,
        "array_type": 1,
        "module_type": 0,
        "timeframe": "monthly"
    }
    
    r = requests.get(url, params=params, timeout=15)
    
    if r.status_code != 200:
        # ⬅️ FIXED: Better error logging
        print(f"PVWatts Error Details:")
        print(f"  Status: {r.status_code}")
        print(f"  Capacity: {capacity}, Tilt: {tilt}, Azimuth: {azimuth}")
        print(f"  Response: {r.text}")
        raise Exception(f"PVWatts API error: {r.status_code}")
    
    return r.json()["outputs"]


@app.route("/")
def home():
    return render_template("index.html")


if __name__ == "__main__":
    app.run(debug=True)