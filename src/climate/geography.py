"""
California geographic boundary, analytical Digital Elevation Model (DEM),
topographic slope/aspect, climate zones, and vegetation classification.
"""

import math
from typing import Dict, List, Tuple, Any

from .models import GeographicPoint

try:
    import _ca_climate_core as _rust_core  # type: ignore[import-not-found]
except ImportError:
    _rust_core = None


# Simplified but accurate California state boundary polygon (lat, lon)
# Ordered counterclockwise from Oregon border coast down to San Diego, east to
# Arizona/Colorado River, north along Nevada border (Lake Tahoe kink) to Oregon.
CALIFORNIA_BOUNDARY_POLYGON: List[Tuple[float, float]] = [
    (42.00, -124.21),  # OR/CA coast (Pelican Beach)
    (41.75, -124.20),  # Crescent City
    (40.80, -124.16),  # Eureka
    (40.44, -124.41),  # Cape Mendocino
    (39.45, -123.81),  # Fort Bragg
    (38.95, -123.73),  # Point Arena
    (38.00, -123.02),  # Point Reyes
    (37.77, -122.51),  # San Francisco
    (36.97, -122.03),  # Santa Cruz
    (36.60, -121.90),  # Monterey
    (35.65, -121.28),  # Big Sur / Piedras Blancas
    (34.45, -120.47),  # Point Conception
    (34.02, -118.50),  # Santa Monica
    (33.46, -117.70),  # Dana Point
    (32.53, -117.12),  # San Diego / Tijuana border
    (32.72, -114.72),  # Yuma / Colorado River
    (33.60, -114.53),  # Blythe
    (34.84, -114.61),  # Needles
    (35.00, -114.63),  # NV/AZ/CA tri-point
    (36.00, -115.65),  # Mojave / NV line
    (37.00, -116.95),  # Death Valley east / NV line
    (38.00, -118.25),  # Mono / NV line
    (39.00, -120.00),  # Lake Tahoe kink
    (42.00, -120.00),  # OR/NV/CA tri-point
]


class CaliforniaClimateZones:
    """
    California climate zone definitions calibrated to NOAA 1991-2020 climate normals
    (monthly mean temperatures in C, diurnal range, humidity, annual precip in mm).
    """

    ZONES: Dict[str, Dict[str, Any]] = {
        "north_coast": {
            "name": "North Coast (Marine / Redwood)",
            "koppen": "Csb",
            "bounds": {"north": 42.0, "south": 38.5, "east": -123.0, "west": -124.5},
            "characteristics": {
                "temperature_range": (8.5, 16.5),   # Mean daily temp winter-summer (C)
                "diurnal_range": 7.0,               # Typical daily swing (C)
                "humidity_range": (74.0, 88.0),     # %
                "precipitation_annual": 1150.0,     # mm
                "wind_pattern": "onshore_marine",
                "base_wind_ms": 5.2,
            },
        },
        "bay_area_central_coast": {
            "name": "Bay Area & Central Coast",
            "koppen": "Csb",
            "bounds": {"north": 38.5, "south": 34.4, "east": -120.5, "west": -123.1},
            "characteristics": {
                "temperature_range": (10.5, 19.5),
                "diurnal_range": 9.5,
                "humidity_range": (64.0, 82.0),
                "precipitation_annual": 540.0,
                "wind_pattern": "onshore_marine",
                "base_wind_ms": 5.5,
            },
        },
        "south_coast": {
            "name": "South Coast (Los Angeles - San Diego)",
            "koppen": "Csa/BSk",
            "bounds": {"north": 34.5, "south": 32.5, "east": -116.8, "west": -120.5},
            "characteristics": {
                "temperature_range": (13.5, 23.0),
                "diurnal_range": 9.5,
                "humidity_range": (55.0, 74.0),
                "precipitation_annual": 340.0,
                "wind_pattern": "onshore_santa_ana",
                "base_wind_ms": 4.2,
            },
        },
        "central_valley_north": {
            "name": "Sacramento Valley",
            "koppen": "Csa",
            "bounds": {"north": 40.6, "south": 38.0, "east": -120.8, "west": -122.6},
            "characteristics": {
                "temperature_range": (8.0, 26.5),
                "diurnal_range": 15.5,
                "humidity_range": (38.0, 78.0),
                "precipitation_annual": 490.0,
                "wind_pattern": "delta_breeze",
                "base_wind_ms": 3.6,
            },
        },
        "central_valley_south": {
            "name": "San Joaquin Valley",
            "koppen": "BSk/Csa",
            "bounds": {"north": 38.0, "south": 34.9, "east": -118.6, "west": -121.2},
            "characteristics": {
                "temperature_range": (8.5, 28.5),
                "diurnal_range": 16.0,
                "humidity_range": (32.0, 76.0),
                "precipitation_annual": 260.0,
                "wind_pattern": "valley_drainage",
                "base_wind_ms": 3.2,
            },
        },
        "sierra_nevada": {
            "name": "Sierra Nevada Mountains",
            "koppen": "Dsb/Dsc",
            "bounds": {"north": 40.5, "south": 35.3, "east": -117.8, "west": -120.8},
            "characteristics": {
                "temperature_range": (-1.5, 18.0),  # Reference at ~1500m before fine lapse
                "diurnal_range": 15.0,
                "humidity_range": (35.0, 72.0),
                "precipitation_annual": 1150.0,
                "wind_pattern": "mountain_slope",
                "base_wind_ms": 6.0,
            },
        },
        "cascade_klamath": {
            "name": "Cascade & Klamath Mountains",
            "koppen": "Csb/Dsb",
            "bounds": {"north": 42.0, "south": 40.4, "east": -120.0, "west": -123.5},
            "characteristics": {
                "temperature_range": (1.5, 19.5),
                "diurnal_range": 15.5,
                "humidity_range": (40.0, 76.0),
                "precipitation_annual": 950.0,
                "wind_pattern": "mountain_slope",
                "base_wind_ms": 5.0,
            },
        },
        "mojave_sonoran_desert": {
            "name": "Mojave & Sonoran Deserts",
            "koppen": "BWh/BWk",
            "bounds": {"north": 37.5, "south": 32.5, "east": -114.1, "west": -117.8},
            "characteristics": {
                "temperature_range": (11.5, 34.5),
                "diurnal_range": 16.5,
                "humidity_range": (16.0, 42.0),
                "precipitation_annual": 115.0,
                "wind_pattern": "desert_thermal",
                "base_wind_ms": 4.8,
            },
        },
    }

    # Map legacy 4-zone names to detailed 8-zone names for backward compatibility
    LEGACY_MAP: Dict[str, str] = {
        "coastal": "bay_area_central_coast",
        "central_valley": "central_valley_south",
        "sierra_nevada": "sierra_nevada",
        "desert": "mojave_sonoran_desert",
    }


class CaliforniaGeography:
    """
    Analytical topography, state boundary mask, climate zone classifier,
    and vegetation mapper for California.
    """

    @staticmethod
    def is_in_california(latitude: float, longitude: float) -> bool:
        """
        Ray-casting point-in-polygon check against the California state boundary.
        """
        if _rust_core is not None:
            return bool(_rust_core.is_in_california(latitude, longitude))
        poly = CALIFORNIA_BOUNDARY_POLYGON
        n = len(poly)
        inside = False
        j = n - 1
        for i in range(n):
            yi, xi = poly[i]
            yj, xj = poly[j]
            intersects = ((yi > latitude) != (yj > latitude)) and (
                longitude < (xj - xi) * (latitude - yi) / ((yj - yi) + 1e-12) + xi
            )
            if intersects:
                inside = not inside
            j = i
        return inside

    @staticmethod
    def estimate_elevation(latitude: float, longitude: float) -> float:
        """
        Smooth, multi-feature analytical Digital Elevation Model (DEM) of California (meters).

        Captures:
        - Sierra Nevada crest (rising from ~2100m at Tahoe to ~3800m near Mt. Whitney)
        - Cascade / Klamath Ranges (Mt. Shasta ~3500m, Lassen, Trinity Alps)
        - Coast Ranges (~600-1100m parallel to Pacific coast)
        - Central Valley trough (~10-120m flat floor)
        - Transverse & Peninsular Ranges (San Gabriel / San Bernardino / San Jacinto ~2000-2800m)
        - Mojave Desert high plateau (~700-1000m)
        - Death Valley basin (down to -86m) & Salton Trough (-69m)
        """
        if _rust_core is not None:
            return float(_rust_core.estimate_elevation(latitude, longitude))
        # Distance from Pacific coastline approximation
        coast_lon = CaliforniaGeography._approx_coast_longitude(latitude)
        dist_from_coast_deg = max(0.0, longitude - coast_lon)

        # Base coastal plain sloping gently upward inland
        elev = 15.0 + 120.0 * min(dist_from_coast_deg, 0.4)

        # 1. Coast Ranges ridge (~0.35 deg inland from coast, 35.0 to 41.5 N)
        if 34.5 <= latitude <= 41.8:
            coast_ridge_dist = dist_from_coast_deg - 0.35
            coast_ridge = 780.0 * math.exp(-((coast_ridge_dist / 0.28) ** 2))
            # Lower gap at Golden Gate / Carquinez Strait (lat ~37.8)
            bay_gap = 1.0 - 0.72 * math.exp(-(((latitude - 37.85) / 0.32) ** 2))
            elev += coast_ridge * bay_gap

        # 2. Central Valley trough (flat alluvial floor between Coast Ranges & Sierra)
        # Axis runs from (40.5, -122.3) down to (35.2, -119.0)
        if 34.8 <= latitude <= 40.7:
            cv_center_lon = -119.0 - (latitude - 35.0) * (3.3 / 5.5)
            cv_dist = abs(longitude - cv_center_lon)
            cv_mask = math.exp(-((cv_dist / 0.55) ** 2))
            # Dampen elevation toward valley floor (20-120m)
            valley_floor = 25.0 + 18.0 * abs(latitude - 38.0)
            elev = elev * (1.0 - 0.88 * cv_mask) + valley_floor * (0.88 * cv_mask)

        # 3. Sierra Nevada crest: runs from (40.3, -120.4) to (36.0, -118.0)
        if 35.2 <= latitude <= 40.8:
            sierra_crest_lon = -118.00 - (latitude - 36.0) * (2.2 / 4.3)
            sierra_dist = longitude - sierra_crest_lon
            # Asymmetric profile: gentler west slope, steep eastern escarpment
            sigma = 0.62 if sierra_dist < 0 else 0.30
            # Peak height rises southward toward High Sierra / Mt. Whitney (~36.58N)
            peak_height = 2200.0 + 1650.0 * math.exp(-(((latitude - 36.6) / 1.4) ** 2))
            sierra = peak_height * math.exp(-((sierra_dist / sigma) ** 2))
            elev += sierra

        # 4. Cascade & Klamath Mountains (Northern CA, > 40.2 N)
        if latitude >= 39.8:
            shasta_d2 = ((latitude - 41.41) / 0.45) ** 2 + ((longitude + 122.19) / 0.55) ** 2
            lassen_d2 = ((latitude - 40.49) / 0.45) ** 2 + ((longitude + 121.50) / 0.55) ** 2
            klamath_d2 = ((latitude - 41.20) / 0.85) ** 2 + ((longitude + 123.10) / 0.70) ** 2
            elev += 2600.0 * math.exp(-shasta_d2) + 1900.0 * math.exp(-lassen_d2) + 1250.0 * math.exp(-klamath_d2)

        # 5. Transverse & Peninsular Ranges (Southern CA)
        san_bernardino_d2 = ((latitude - 34.18) / 0.32) ** 2 + ((longitude + 117.0) / 0.75) ** 2
        san_jacinto_d2 = ((latitude - 33.75) / 0.35) ** 2 + ((longitude + 116.7) / 0.40) ** 2
        laguna_d2 = ((latitude - 32.95) / 0.45) ** 2 + ((longitude + 116.5) / 0.30) ** 2
        elev += (
            2100.0 * math.exp(-san_bernardino_d2)
            + 1650.0 * math.exp(-san_jacinto_d2)
            + 1100.0 * math.exp(-laguna_d2)
        )

        # 6. Mojave Plateau & Modoc Plateau (High desert)
        if longitude > -118.2 and 34.2 <= latitude <= 37.5:
            mojave_blend = 1.0 / (1.0 + math.exp(-(longitude + 117.5) * 4.0))
            elev = max(elev, 720.0 * mojave_blend)
        if latitude > 40.5 and longitude > -121.2:
            elev = max(elev, 1350.0)  # Modoc Plateau

        # 7. Death Valley (-86 m) and Salton Trough (-69 m) depressions
        dv_d2 = ((latitude - 36.25) / 0.35) ** 2 + ((longitude + 116.82) / 0.22) ** 2
        salton_d2 = ((latitude - 33.30) / 0.40) ** 2 + ((longitude + 115.85) / 0.30) ** 2
        elev -= 920.0 * math.exp(-dv_d2)
        elev -= 800.0 * math.exp(-salton_d2)

        # Clamp to California's true elevation extremes (Badwater Basin -86m to Mt. Whitney 4421m)
        return float(max(-86.0, min(4421.0, elev)))

    @staticmethod
    def _approx_coast_longitude(latitude: float) -> float:
        """Piecewise-linear approximation of California's Pacific coastline longitude."""
        # Reference points (lat, lon) from south to north
        pts = [
            (32.5, -117.12),
            (34.0, -118.50),
            (34.45, -120.47),
            (36.6, -121.90),
            (37.8, -122.51),
            (39.5, -123.81),
            (40.44, -124.41),
            (42.0, -124.21),
        ]
        if latitude <= pts[0][0]:
            return pts[0][1]
        if latitude >= pts[-1][0]:
            return pts[-1][1]
        for (lat0, lon0), (lat1, lon1) in zip(pts[:-1], pts[1:]):
            if lat0 <= latitude <= lat1:
                t = (latitude - lat0) / (lat1 - lat0)
                return lon0 + t * (lon1 - lon0)
        return -122.0

    @classmethod
    def calculate_slope_and_aspect(
        cls, point: GeographicPoint, delta_deg: float = 0.01
    ) -> Tuple[float, float]:
        """
        Calculate deterministic topographic slope angle (degrees) and aspect
        (degrees azimuth, 0=N, 90=E, 180=S, 270=W) via central finite differences
        on the California DEM.
        """
        lat, lon = point.latitude, point.longitude
        z_n = cls.estimate_elevation(lat + delta_deg, lon)
        z_s = cls.estimate_elevation(lat - delta_deg, lon)
        z_e = cls.estimate_elevation(lat, lon + delta_deg)
        z_w = cls.estimate_elevation(lat, lon - delta_deg)

        # Convert degree spacing to meters
        dy_m = 2.0 * delta_deg * 111320.0
        dx_m = 2.0 * delta_deg * 111320.0 * max(math.cos(math.radians(lat)), 0.1)

        dz_dy = (z_n - z_s) / dy_m
        dz_dx = (z_e - z_w) / dx_m

        grad_mag = math.hypot(dz_dx, dz_dy)
        # Scale up gently for sub-grid micro-terrain steepness in mountainous zones
        slope_deg = min(48.0, math.degrees(math.atan(grad_mag * 2.8)))

        if grad_mag < 1e-6:
            aspect_deg = 180.0
        else:
            # Aspect is the downhill direction (-grad z), clockwise from North
            aspect_rad = math.atan2(-dz_dx, -dz_dy)
            aspect_deg = math.degrees(aspect_rad) % 360.0

        return float(round(slope_deg, 2)), float(round(aspect_deg, 2))

    @classmethod
    def determine_climate_zone(cls, point: GeographicPoint) -> str:
        """
        Determine the accurate California climate zone for any geographic point
        using topography, coastline distance, and latitude.
        """
        lat, lon = point.latitude, point.longitude
        elev = point.elevation if point.elevation != 0.0 else cls.estimate_elevation(lat, lon)
        coast_lon = cls._approx_coast_longitude(lat)
        dist_from_coast = lon - coast_lon

        # 1. Cascade & Klamath mountains (Northern CA inland / high terrain)
        if lat >= 40.3 and dist_from_coast > 0.55:
            return "cascade_klamath"

        # 2. High Sierra Nevada mountains
        if 35.3 <= lat <= 40.4 and elev >= 950.0 and -121.0 <= lon <= -117.6:
            return "sierra_nevada"

        # 3. Mojave & Sonoran Deserts (rain shadow east of Sierra / Peninsular ranges)
        if (lat < 37.6 and lon > -117.5 and elev < 1600.0) or (
            lat < 34.0 and lon > -116.4
        ):
            return "mojave_sonoran_desert"

        # 4. Coastal marine strips (within ~0.65 deg of ocean, low-to-mid elevation)
        if dist_from_coast <= 0.70:
            if lat >= 38.6:
                return "north_coast"
            if lat >= 34.45:
                return "bay_area_central_coast"
            return "south_coast"

        # 5. South Coast / Inland Empire corridor
        if lat < 34.6 and lon <= -116.4:
            return "south_coast"

        # 6. Central Valley (North = Sacramento Valley, South = San Joaquin Valley)
        if 34.8 <= lat <= 40.5 and elev < 600.0:
            if lat >= 38.0:
                return "central_valley_north"
            return "central_valley_south"

        # Fallback by elevation / latitude
        if elev >= 1100.0:
            return "sierra_nevada" if lat < 40.3 else "cascade_klamath"
        return "central_valley_south"

    @classmethod
    def determine_vegetation_type(cls, point: GeographicPoint) -> str:
        """
        Determine dominant California vegetation / fuel type from elevation,
        climate zone, and latitude.
        """
        zone = cls.determine_climate_zone(point)
        elev = point.elevation if point.elevation != 0.0 else cls.estimate_elevation(
            point.latitude, point.longitude
        )

        if zone in ("sierra_nevada", "cascade_klamath"):
            if elev >= 1200.0:
                return "coniferous_forest"
            return "oak_woodland"
        if zone == "north_coast":
            return "coniferous_forest"
        if zone == "mojave_sonoran_desert":
            return "desert_shrub"
        if zone in ("central_valley_north", "central_valley_south"):
            if elev < 180.0:
                return "agricultural"
            return "grassland"
        if zone == "south_coast":
            return "chaparral"
        if zone == "bay_area_central_coast":
            if elev >= 350.0:
                return "chaparral"
            return "oak_woodland"
        return "grassland"
