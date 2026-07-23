import csv
from decimal import Decimal
from pathlib import Path
from typing import List, Dict, Tuple, Union, Optional

import requests
from django.conf import settings
from django.core.cache import cache
from geopy.distance import geodesic

from .models import FuelStation


class RouteOptimizer:
    def __init__(self):
        # Using public OSRM instance - you can also host your own
        self.OSRM_BASE_URL = 'https://router.project-osrm.org'
        self.NOMINATIM_BASE_URL = 'https://nominatim.openstreetmap.org'
        self.fuel_prices_csv = settings.BASE_DIR / 'fuel-prices.csv'

    def geocode_location(self, location: str) -> Tuple[Optional[float], Optional[float]]:
        """Convert location string to coordinates using Nominatim."""
        url = f'{self.NOMINATIM_BASE_URL}/search'
        params = {
            'q': location,
            'format': 'json',
            'limit': 10,
            'countrycodes': 'us'  # Limit to USA
        }
        headers = {
            'User-Agent': 'RouteOptimizer/1.0'
        }
        try:
            response = requests.get(url, params=params, headers=headers, timeout=15)
            response.raise_for_status()
        except requests.RequestException as exc:
            raise ValueError(f"Nominatim API request failed: {exc}") from exc

        data = response.json()
        if not data:
            return None, None

        for result in data:
            if 'lat' in result and 'lon' in result:
                return float(result['lat']), float(result['lon'])

        return None, None

    def load_station_data_from_csv(self, csv_path: Optional[Union[str, Path]] = None, geocode: bool = True) -> int:
        """Load fuel stations from the provided CSV file into the database."""
        csv_path = Path(csv_path or self.fuel_prices_csv)
        if not csv_path.exists():
            return 0

        created_count = 0
        with open(csv_path, mode='r', encoding='utf-8-sig', newline='') as file:
            reader = csv.DictReader(file)
            for row in reader:
                opis_id = row.get('OPIS Truckstop ID', '').strip()
                if not opis_id:
                    continue

                if FuelStation.objects.filter(opis_id=int(opis_id)).exists():
                    continue

                station = FuelStation.objects.create(
                    opis_id=int(opis_id),
                    name=row.get('Truckstop Name', '').strip(),
                    address=row.get('Address', '').strip(),
                    city=row.get('City', '').strip(),
                    state=(row.get('State', '').strip() or '')[:2].upper(),
                    rack_id=int(row.get('Rack ID', 0) or 0),
                    retail_price=Decimal(str(row.get('Retail Price', '0') or '0')),
                    lat=None,
                    lon=None,
                )
                if geocode:
                    self._geocode_station(station)
                created_count += 1

        return created_count

    def ensure_station_data_loaded(self, csv_path: Optional[Union[str, Path]] = None, geocode: bool = False) -> int:
        """Populate the local station table if it is empty."""
        if FuelStation.objects.exists():
            return FuelStation.objects.count()
        return self.load_station_data_from_csv(csv_path=csv_path, geocode=geocode)

    def _geocode_station(self, station: FuelStation) -> bool:
        if station.lat is not None and station.lon is not None:
            return True

        location = ', '.join(filter(None, [station.address, station.city, station.state, 'USA']))
        if not location:
            return False

        lat, lon = self.geocode_location(location)
        if lat is None or lon is None:
            return False

        station.lat = lat
        station.lon = lon
        station.save(update_fields=['lat', 'lon'])
        return True

    def get_route(self, start_lat: float, start_lon: float, end_lat: float, end_lon: float) -> Dict[str, Union[float, List]]:
        """Get route using OSRM"""

        # Get route from OSRM
        url = f'{self.OSRM_BASE_URL}/route/v1/driving/{start_lon},{start_lat};{end_lon},{end_lat}'
        params = {
            'overview': 'full',
            'geometries': 'geojson',
            'steps': 'true'
        }
        response = requests.get(url, params=params, timeout=30)
        response.raise_for_status()
        data = response.json()

        if data['code'] != 'Ok':
            raise ValueError("Could not calculate route")

        route = data['routes'][0]

        # Decode the polyline to get route points
        coordinates = route['geometry']['coordinates']

        return {
            'distance': route['distance'] / 1609.34,  # Convert meters to miles
            'duration': route['duration'] / 3600,  # Convert seconds to hours
            'geometry': coordinates,
            'steps': route['legs'][0]['steps']
        }


    def calculate_distance(self, point1: Tuple[float, float], point2: Tuple[float, float]) -> float:
        """Check the cache for a pre-calculated distance or calculate and cache it."""

        cache_key = f"distance_{point1[0]}_{point1[1]}_{point2[0]}_{point2[1]}"
        cached_distance = cache.get(cache_key)

        if cached_distance is not None:
            return cached_distance

        # If the distance is not in cache, calculate it
        distance = geodesic(point1, point2).miles

        # Cache the calculated distance for future use (expire in 24 hours)
        cache.set(cache_key, distance, timeout=86400)
        return distance
    

    def find_optimal_fuel_stops(
            self,
            start_coords: Tuple[float, float],
            end_coords: Tuple[float, float],
            route_coordinates: List[List[float]],
            total_distance: float,
            tank_range: float,
            mpg: float
    ) -> Dict[str, Union[List[Dict[str, Union[str, float, Dict[str, float]]]], float]]:
        """Find cost-effective fuel stops along the route."""
        self.ensure_station_data_loaded(geocode=False)

        fuel_stops = []
        remaining_range = tank_range
        last_stop_coords = start_coords
        cumulative_distance = 0.0
        stations = list(FuelStation.objects.exclude(lat__isnull=True).exclude(lon__isnull=True))

        sample_interval = max(1, len(route_coordinates) // max(1, int(total_distance / 80)))
        sampled_points = route_coordinates[::sample_interval]

        for i, point in enumerate(sampled_points):
            if i > 0:
                prev_point = sampled_points[i - 1]
                distance_covered = self.calculate_distance(
                    (prev_point[1], prev_point[0]),
                    (point[1], point[0])
                )
                cumulative_distance += distance_covered
                remaining_range -= distance_covered

            progress = min(cumulative_distance, total_distance)

            if remaining_range <= (tank_range * 0.25) and progress < total_distance:
                nearby_stations = []
                search_radius = tank_range * 0.2
                current_coords = (point[1], point[0])

                for station in stations:
                    distance = self.calculate_distance(current_coords, (station.lat, station.lon))
                    if distance > search_radius:
                        continue

                    deviation = (
                        distance +
                        self.calculate_distance((station.lat, station.lon), end_coords) -
                        self.calculate_distance(current_coords, end_coords)
                    )
                    score = float(station.retail_price) + (deviation * 0.05)
                    nearby_stations.append({
                        'station': station,
                        'distance': distance,
                        'deviation': deviation,
                        'score': score
                    })

                if nearby_stations:
                    best_station = min(nearby_stations, key=lambda item: item['score'])
                    distance_since_last = self.calculate_distance(last_stop_coords, (
                        best_station['station'].lat, best_station['station'].lon
                    ))
                    gallons_needed = max(distance_since_last / mpg, 0.0)
                    stop_cost = float(best_station['station'].retail_price) * gallons_needed

                    fuel_stops.append({
                        'station_id': best_station['station'].opis_id,
                        'name': best_station['station'].name,
                        'location': {
                            'lat': best_station['station'].lat,
                            'lng': best_station['station'].lon
                        },
                        'price': float(best_station['station'].retail_price),
                        'distance_from_start': round(progress, 2),
                        'gallons': round(gallons_needed, 2),
                        'cost': round(stop_cost, 2)
                    })

                    last_stop_coords = (best_station['station'].lat, best_station['station'].lon)
                    remaining_range = tank_range

        total_cost = round(sum(stop['cost'] for stop in fuel_stops), 2)
        return {
            'fuel_stops': fuel_stops,
            'total_cost': total_cost,
            'total_distance': round(total_distance, 2)
        }

    def get_stop_details(self, stops: List[Dict]) -> Dict:
        """Get detailed information about the fuel stops"""

        return {
            'number_of_stops': len(stops),
            'total_gallons': sum(stop['gallons'] for stop in stops),
            'average_price': sum(stop['price'] for stop in stops) / len(stops) if stops else 0,
            'stops': stops
        }