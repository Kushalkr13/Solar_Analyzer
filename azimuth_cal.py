import math
import requests
from typing import List, Tuple, Dict, Optional

# ====================================================================================
# ENHANCED ROOF GEOMETRY CALCULATIONS
# ====================================================================================

def haversine_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate distance between two points in meters using Haversine formula"""
    R = 6371000  # Earth radius in meters
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)
    
    a = (math.sin(delta_phi/2)**2 + 
         math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda/2)**2)
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))
    
    return R * c


def calculate_bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """
    Calculate bearing (azimuth) from point 1 to point 2.
    Returns: 0-360° (0°=North, 90°=East, 180°=South, 270°=West)
    
    Formula: θ = atan2(sin(Δλ)⋅cos(φ2), cos(φ1)⋅sin(φ2) − sin(φ1)⋅cos(φ2)⋅cos(Δλ))
    """
    lat1_rad = math.radians(lat1)
    lat2_rad = math.radians(lat2)
    delta_lon = math.radians(lon2 - lon1)
    
    x = math.sin(delta_lon) * math.cos(lat2_rad)
    y = (math.cos(lat1_rad) * math.sin(lat2_rad) - 
         math.sin(lat1_rad) * math.cos(lat2_rad) * math.cos(delta_lon))
    
    bearing = math.atan2(x, y)
    bearing_degrees = (math.degrees(bearing) + 360) % 360
    
    return bearing_degrees


def analyze_roof_planes(coords: List[Tuple[float, float]], 
                        latitude: float) -> List[Dict]:
    """
    Analyze all potential roof planes from building polygon.
    
    Returns list of roof planes sorted by suitability for solar installation.
    Each plane includes: azimuth, relative_size, solar_efficiency_factor
    """
    if len(coords) < 3:
        return []
    
    roof_planes = []
    
    # Analyze each edge of the building
    for i in range(len(coords)):
        lat1, lon1 = coords[i]
        lat2, lon2 = coords[(i + 1) % len(coords)]
        
        # Calculate edge bearing (wall direction)
        wall_bearing = calculate_bearing(lat1, lon1, lat2, lon2)
        
        # Calculate edge length
        edge_length = haversine_distance(lat1, lon1, lat2, lon2)
        
        # Roof plane is perpendicular to wall
        # We get two possible orientations (inside/outside)
        roof_azimuth_1 = (wall_bearing + 90) % 360
        roof_azimuth_2 = (wall_bearing - 90 + 360) % 360
        
        # Choose the one facing closer to equator (better for solar)
        ideal_azimuth = 180 if latitude > 0 else 0  # South in N.Hemisphere, North in S.Hemisphere
        
        diff1 = min(abs(roof_azimuth_1 - ideal_azimuth), 360 - abs(roof_azimuth_1 - ideal_azimuth))
        diff2 = min(abs(roof_azimuth_2 - ideal_azimuth), 360 - abs(roof_azimuth_2 - ideal_azimuth))
        
        best_azimuth = roof_azimuth_1 if diff1 < diff2 else roof_azimuth_2
        
        # Calculate solar efficiency based on deviation from ideal
        azimuth_deviation = min(abs(best_azimuth - ideal_azimuth), 
                               360 - abs(best_azimuth - ideal_azimuth))
        
        # Efficiency factor (cosine loss)
        # 0° deviation = 100%, 90° deviation = 0%
        efficiency = math.cos(math.radians(azimuth_deviation))
        
        roof_planes.append({
            'azimuth': round(best_azimuth, 1),
            'edge_length': edge_length,
            'relative_size': edge_length,  # Will normalize later
            'efficiency_factor': round(efficiency, 3),
            'deviation_from_ideal': round(azimuth_deviation, 1),
            'edge_start': (lat1, lon1),
            'edge_end': (lat2, lon2)
        })
    
    # Normalize relative sizes
    total_length = sum(p['edge_length'] for p in roof_planes)
    for plane in roof_planes:
        plane['relative_size'] = round(plane['edge_length'] / total_length, 3)
    
    # Group similar azimuths (within 15° tolerance)
    grouped_planes = []
    for plane in roof_planes:
        merged = False
        for group in grouped_planes:
            if abs(plane['azimuth'] - group['azimuth']) < 15:
                # Merge into existing group
                group['relative_size'] += plane['relative_size']
                group['edge_length'] += plane['edge_length']
                # Weight-average the efficiency
                total_size = group['edge_length']
                group['efficiency_factor'] = round(
                    (group['efficiency_factor'] * (total_size - plane['edge_length']) + 
                     plane['efficiency_factor'] * plane['edge_length']) / total_size, 3
                )
                merged = True
                break
        
        if not merged:
            grouped_planes.append(plane.copy())
    
    # Sort by suitability: efficiency × size
    for plane in grouped_planes:
        plane['suitability_score'] = plane['efficiency_factor'] * plane['relative_size']
    
    grouped_planes.sort(key=lambda x: x['suitability_score'], reverse=True)
    
    return grouped_planes


def calculate_optimal_tilt(latitude: float, 
                          optimization: str = 'year_round') -> float:
    """
    Calculate optimal tilt angle based on latitude and usage pattern.
    
    Standard formulas from solar engineering literature:
    - Year-round: 0.9 × |latitude|
    - Summer-peak: |latitude| - 15°
    - Winter-peak: |latitude| + 15°
    
    Args:
        latitude: Location latitude (-90 to 90)
        optimization: 'year_round', 'summer', 'winter'
    
    Returns:
        Optimal tilt angle in degrees (0-60)
    """
    abs_lat = abs(latitude)
    
    if optimization == 'summer':
        tilt = abs_lat - 15
    elif optimization == 'winter':
        tilt = abs_lat + 15
    else:  # year_round (default)
        tilt = abs_lat * 0.9
    
    # Clamp to practical range
    return max(5, min(60, round(tilt, 1)))


def estimate_roof_pitch_from_building_type(building_tags: Dict) -> Optional[float]:
    """
    Estimate roof pitch from OSM building tags.
    
    Common patterns:
    - Flat roofs: 0-5° (commercial, modern apartments)
    - Low pitch: 10-20° (some residential)
    - Medium pitch: 20-35° (typical residential)
    - Steep pitch: 35-45° (traditional homes, snow areas)
    """
    if not building_tags:
        return None
    
    # Check roof shape tag
    roof_shape = building_tags.get('roof:shape', '').lower()
    building_type = building_tags.get('building', '').lower()
    
    pitch_estimates = {
        'flat': 2,
        'skillion': 15,
        'gabled': 30,
        'hipped': 28,
        'gambrel': 35,
        'mansard': 40,
        'pyramidal': 30
    }
    
    if roof_shape in pitch_estimates:
        return pitch_estimates[roof_shape]
    
    # Infer from building type
    if building_type in ['commercial', 'retail', 'industrial', 'warehouse']:
        return 5  # Typically flat
    elif building_type in ['house', 'residential', 'detached', 'cabin']:
        return 30  # Typical residential pitch
    elif building_type in ['apartments', 'dormitory']:
        return 10  # Often low-pitch
    
    return None  # Unknown


def get_best_solar_configuration(coords: List[Tuple[float, float]], 
                                latitude: float,
                                building_tags: Optional[Dict] = None) -> Dict:
    """
    Determine the best solar panel configuration for a building.
    
    Returns:
        Dictionary with primary configuration and alternatives
    """
    # Analyze all roof planes
    roof_planes = analyze_roof_planes(coords, latitude)
    
    if not roof_planes:
        # Fallback to default
        return {
            'primary': {
                'azimuth': 180 if latitude > 0 else 0,
                'tilt': calculate_optimal_tilt(latitude),
                'confidence': 'low',
                'notes': 'Default configuration - no building data available'
            }
        }
    
    # Get the best plane
    best_plane = roof_planes[0]
    
    # Determine tilt
    # Priority: 1) OSM roof data, 2) Latitude-based optimal
    estimated_pitch = estimate_roof_pitch_from_building_type(building_tags)
    
    if estimated_pitch is not None and estimated_pitch < 10:
        # Flat roof - use optimal tilt for latitude
        tilt = calculate_optimal_tilt(latitude)
        tilt_source = 'optimal_for_flat_roof'
    elif estimated_pitch is not None:
        # Pitched roof - use actual roof pitch
        tilt = estimated_pitch
        tilt_source = 'estimated_from_building_type'
    else:
        # Unknown - use latitude-based optimal
        tilt = calculate_optimal_tilt(latitude)
        tilt_source = 'latitude_based_optimal'
    
    # Build response
    result = {
        'primary': {
            'azimuth': best_plane['azimuth'],
            'tilt': tilt,
            'efficiency_factor': best_plane['efficiency_factor'],
            'relative_roof_area': best_plane['relative_size'],
            'deviation_from_ideal': best_plane['deviation_from_ideal'],
            'confidence': 'medium',
            'tilt_source': tilt_source,
            'notes': f"Best roof plane faces {azimuth_to_direction(best_plane['azimuth'])}"
        }
    }
    
    # Add alternative planes if available
    if len(roof_planes) > 1:
        result['alternatives'] = []
        for plane in roof_planes[1:4]:  # Top 3 alternatives
            result['alternatives'].append({
                'azimuth': plane['azimuth'],
                'tilt': tilt,
                'efficiency_factor': plane['efficiency_factor'],
                'relative_roof_area': plane['relative_size'],
                'notes': f"Faces {azimuth_to_direction(plane['azimuth'])}"
            })
    
    # Add recommendations
    result['recommendations'] = []
    
    if best_plane['efficiency_factor'] < 0.85:
        result['recommendations'].append(
            f"⚠ Non-ideal orientation ({best_plane['deviation_from_ideal']:.0f}° from optimal). "
            f"Expected {(1-best_plane['efficiency_factor'])*100:.0f}% production loss vs. ideal."
        )
    
    if tilt < 10:
        result['recommendations'].append(
            "💡 Flat roof detected. Consider tilted racking systems for better performance."
        )
    
    if len(roof_planes) > 2:
        result['recommendations'].append(
            "🏠 Complex roof geometry detected. Multiple orientations available - "
            "consider split arrays on different planes."
        )
    
    return result


def azimuth_to_direction(azimuth: float) -> str:
    """Convert azimuth angle to compass direction"""
    directions = [
        (0, "North"), (22.5, "North-Northeast"), (45, "Northeast"),
        (67.5, "East-Northeast"), (90, "East"), (112.5, "East-Southeast"),
        (135, "Southeast"), (157.5, "South-Southeast"), (180, "South"),
        (202.5, "South-Southwest"), (225, "Southwest"), (247.5, "West-Southwest"),
        (270, "West"), (292.5, "West-Northwest"), (315, "Northwest"),
        (337.5, "North-Northwest"), (360, "North")
    ]
    
    for i, (angle, direction) in enumerate(directions):
        if azimuth < angle + 11.25:
            return direction
    return "North"


# ====================================================================================
# USAGE EXAMPLE
# ====================================================================================

if __name__ == "__main__":
    # Example: Rectangular building
    building_coords = [
        (43.7065, -79.3471),  # Northwest corner
        (43.7068, -79.3471),  # Northeast corner
        (43.7068, -79.3465),  # Southeast corner
        (43.7065, -79.3465)   # Southwest corner
    ]
    
    building_tags = {
        'building': 'house',
        'roof:shape': 'gabled'
    }
    
    config = get_best_solar_configuration(
        building_coords, 
        latitude=43.7065,
        building_tags=building_tags
    )
    
    print("=" * 60)
    print("SOLAR CONFIGURATION ANALYSIS")
    print("=" * 60)
    print(f"\nPrimary Configuration:")
    print(f"  Azimuth: {config['primary']['azimuth']}° ({azimuth_to_direction(config['primary']['azimuth'])})")
    print(f"  Tilt: {config['primary']['tilt']}°")
    print(f"  Efficiency: {config['primary']['efficiency_factor']*100:.1f}%")
    print(f"  Roof Coverage: {config['primary']['relative_roof_area']*100:.1f}%")
    print(f"  Notes: {config['primary']['notes']}")
    
    if 'alternatives' in config:
        print(f"\nAlternative Configurations:")
        for i, alt in enumerate(config['alternatives'], 1):
            print(f"  {i}. {azimuth_to_direction(alt['azimuth'])} ({alt['azimuth']}°) - "
                  f"{alt['efficiency_factor']*100:.1f}% efficiency")
    
    if config['recommendations']:
        print(f"\nRecommendations:")
        for rec in config['recommendations']:
            print(f"  {rec}")